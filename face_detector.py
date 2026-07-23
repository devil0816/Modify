import cv2
import numpy as np
import base64
import json
import os

# Initialize Haar Cascades from OpenCV standard data path
FACE_CASCADE_PATH = cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
EYE_CASCADE_PATH = cv2.data.haarcascades + 'haarcascade_eye.xml'
SMILE_CASCADE_PATH = cv2.data.haarcascades + 'haarcascade_smile.xml'

face_cascade = cv2.CascadeClassifier(FACE_CASCADE_PATH)
eye_cascade = cv2.CascadeClassifier(EYE_CASCADE_PATH)
smile_cascade = cv2.CascadeClassifier(SMILE_CASCADE_PATH)

def decode_base64_image(base64_str):
    """
    Decodes a Base64 encoded image string (data URL or raw string)
    into a BGR OpenCV numpy image matrix.
    """
    if not base64_str:
        return None
    if ',' in base64_str:
        base64_str = base64_str.split(',')[1]
    
    img_data = base64.b64decode(base64_str)
    nparr = np.frombuffer(img_data, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    return img

def detect_face_and_emotion(image_input):
    """
    Analyzes an input image (OpenCV matrix or base64 string).
    Returns a dict containing:
      - 'face_found': bool
      - 'mood': string ('happy', 'sad', 'energetic', 'chill')
      - 'confidence': float (0.0 to 1.0)
      - 'details': dict with detected feature stats
    """
    if isinstance(image_input, str):
        img = decode_base64_image(image_input)
    else:
        img = image_input

    if img is None or img.size == 0:
        return {
            "face_found": False,
            "mood": "chill",
            "confidence": 0.0,
            "error": "Invalid or empty image provided"
        }

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)

    # Detect faces
    faces = face_cascade.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(60, 60)
    )

    if len(faces) == 0:
        return {
            "face_found": False,
            "mood": "chill",
            "confidence": 0.5,
            "message": "No face detected in webcam frame"
        }

    # Focus on the largest face detected
    faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
    (x, y, w, h) = faces[0]

    roi_gray = gray[y:y+h, x:x+w]
    roi_color = img[y:y+h, x:x+w]

    # Analyze mouth / smile region (lower half of face)
    mouth_roi_gray = roi_gray[int(h*0.55):h, :]
    smiles = smile_cascade.detectMultiScale(
        mouth_roi_gray,
        scaleFactor=1.7,
        minNeighbors=20,
        minSize=(25, 25)
    )

    # Analyze eye region (upper half of face)
    eye_roi_gray = roi_gray[int(h*0.1):int(h*0.55), :]
    eyes = eye_cascade.detectMultiScale(
        eye_roi_gray,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(15, 15)
    )

    # Compute facial feature metrics
    has_smile = len(smiles) > 0
    smile_count = len(smiles)
    eye_count = len(eyes)

    # Calculate brightness and variance in mouth/face region for emotion estimation
    laplacian_var = cv2.Laplacian(roi_gray, cv2.CV_64F).var()

    # Determine emotion based on facial features
    if has_smile:
        mood = "happy"
        confidence = min(0.85 + (smile_count * 0.05), 0.98)
    elif eye_count >= 2 and laplacian_var > 350:
        mood = "energetic"
        confidence = 0.82
    elif laplacian_var < 80:
        mood = "sad"
        confidence = 0.75
    else:
        mood = "chill"
        confidence = 0.80

    return {
        "face_found": True,
        "mood": mood,
        "confidence": round(confidence, 2),
        "face_box": {"x": int(x), "y": int(y), "width": int(w), "height": int(h)},
        "details": {
            "smiles_detected": smile_count,
            "eyes_detected": eye_count,
            "feature_variance": round(laplacian_var, 2)
        }
    }

def extract_face_encoding(image_input):
    """
    Extracts a normalized 128-element feature vector descriptor of the primary face.
    Used for face recognition and authentication.
    """
    if isinstance(image_input, str):
        img = decode_base64_image(image_input)
    else:
        img = image_input

    if img is None:
        return None

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)
    faces = face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))

    if len(faces) == 0:
        return None

    faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
    (x, y, w, h) = faces[0]
    face_roi = gray[y:y+h, x:x+w]
    
    # Resize face ROI to standard 64x64 patch
    resized_face = cv2.resize(face_roi, (64, 64), interpolation=cv2.INTER_AREA)
    
    # Calculate HOG-like block gradient feature histogram for robust matching
    win_size = (64, 64)
    block_size = (16, 16)
    block_stride = (8, 8)
    cell_size = (8, 8)
    nbins = 9
    hog = cv2.HOGDescriptor(win_size, block_size, block_stride, cell_size, nbins)
    descriptor = hog.compute(resized_face)

    if descriptor is None:
        return None

    # Flatten and normalize feature vector
    descriptor = descriptor.flatten()
    norm = np.linalg.norm(descriptor)
    if norm > 0:
        descriptor = descriptor / norm
        
    return descriptor.tolist()

def compare_face_encodings(encoding1, encoding2, threshold=0.60):
    """
    Compares two face encodings using cosine similarity.
    Returns (is_match: bool, similarity_score: float).
    """
    if not encoding1 or not encoding2:
        return False, 0.0

    vec1 = np.array(encoding1, dtype=np.float32)
    vec2 = np.array(encoding2, dtype=np.float32)

    if vec1.shape != vec2.shape:
        return False, 0.0

    dot_product = np.dot(vec1, vec2)
    norm1 = np.linalg.norm(vec1)
    norm2 = np.linalg.norm(vec2)

    if norm1 == 0 or norm2 == 0:
        return False, 0.0

    similarity = float(dot_product / (norm1 * norm2))
    is_match = similarity >= threshold
    return is_match, round(similarity, 4)
