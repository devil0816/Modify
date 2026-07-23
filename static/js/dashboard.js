document.addEventListener('DOMContentLoaded', () => {
    const video = document.getElementById('webcam');
    const canvas = document.getElementById('canvas');
    const snapBtn = document.getElementById('snap');
    const registerFaceBtn = document.getElementById('registerFaceBtn');
    const moodBadge = document.getElementById('moodBadge');
    const moodWord = document.getElementById('moodWord');
    const webcamContainer = document.getElementById('webcamContainer');
    const playerTitle = document.getElementById('playerTitle');
    const playerArtist = document.getElementById('playerArtist');
    const playTrackApiBtn = document.getElementById('playTrackApiBtn');

    let currentTrackId = null;

    const MOOD_COLORS = {
        happy: '#ffb703',
        energetic: '#fb8500',
        sad: '#2a9d8f',
        chill: '#1DB954'
    };

    // --- Webcam ---
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
        navigator.mediaDevices.getUserMedia({
            video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }
        })
        .then(stream => { video.srcObject = stream; })
        .catch(err => {
            console.error("Webcam error:", err);
            webcamContainer.innerHTML = '<div class="webcam-error" style="padding:15px;color:#ff5555;text-align:center;">Camera access denied or unavailable.<br><small>Note: Mobile browsers block camera on HTTP.</small></div>';
        });
    } else {
        webcamContainer.innerHTML = '<div class="webcam-error" style="padding:15px;color:#ff5555;text-align:center;">Camera requires HTTPS on mobile.<br><small>Open via localhost or an HTTPS URL.</small></div>';
    }

    function captureFrame() {
        const context = canvas.getContext('2d');
        canvas.width = video.videoWidth || 640;
        canvas.height = video.videoHeight || 480;
        context.drawImage(video, 0, 0, canvas.width, canvas.height);
        return canvas.toDataURL('image/jpeg', 0.85);
    }

    // --- Mood Scan ---
    snapBtn.addEventListener('click', async () => {
        if (!video.srcObject) { alert("Webcam is not active."); return; }
        webcamContainer.classList.add('scanning');
        snapBtn.disabled = true;
        snapBtn.innerText = "Analyzing Face...";
        try {
            const imageData = captureFrame();
            const response = await fetch('/api/detect-mood', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ image: imageData })
            });
            const data = await response.json();
            if (response.ok) {
                const mood = data.mood || 'chill';
                moodWord.innerText = mood.toUpperCase();
                moodBadge.style.backgroundColor = MOOD_COLORS[mood] || '#1DB954';
                if (data.track) {
                    currentTrackId = data.track.spotify_track_id;
                    playerTitle.innerText = data.track.title;
                    playerArtist.innerText = `by ${data.track.artist}`;
                } else {
                    playerArtist.innerText = `Detected mood: ${mood}`;
                }
            } else {
                alert(data.error || "Failed to analyze face.");
            }
        } catch (err) {
            console.error("Scan error:", err);
            alert("Error communicating with face recognition server.");
        } finally {
            webcamContainer.classList.remove('scanning');
            snapBtn.disabled = false;
            snapBtn.innerText = "Scan My Mood";
        }
    });

    // --- Register Face ---
    registerFaceBtn.addEventListener('click', async () => {
        if (!video.srcObject) { alert("Webcam is not active."); return; }
        registerFaceBtn.disabled = true;
        registerFaceBtn.innerText = "Registering...";
        try {
            const imageData = captureFrame();
            const response = await fetch('/api/register-face', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ image: imageData })
            });
            const data = await response.json();
            if (response.ok) {
                alert(data.message || "Face registered successfully!");
                registerFaceBtn.style.backgroundColor = "#1DB954";
                registerFaceBtn.innerText = "Face Registered ✓";
            } else {
                alert(data.error || "Failed to register face.");
            }
        } catch (err) {
            console.error("Face registration error:", err);
            alert("Failed to register face.");
        } finally {
            if (registerFaceBtn.innerText !== "Face Registered ✓") {
                registerFaceBtn.disabled = false;
                registerFaceBtn.innerText = "Register Face ID";
            }
        }
    });

    // --- Spotify Web Playback SDK ---
    let webPlayerDeviceId = null;
    let dashPlayerInstance = null;

    window.onSpotifyWebPlaybackSDKReady = () => {
        fetch('/api/spotify-token')
            .then(res => res.json())
            .then(data => {
                if (!data.access_token) return;
                const player = new Spotify.Player({
                    name: 'MOODIFY Player',
                    getOAuthToken: cb => { cb(data.access_token); },
                    volume: 0.85
                });
                dashPlayerInstance = player;

                player.addListener('ready', ({ device_id }) => {
                    console.log('Spotify Web Player Ready:', device_id);
                    webPlayerDeviceId = device_id;
                });

                player.addListener('player_state_changed', state => {
                    if (!state) return;
                    const track = state.track_window.current_track;
                    if (track) {
                        playerTitle.innerText = track.name;
                        playerArtist.innerText = track.artists.map(a => a.name).join(', ');
                        const coverArt = document.getElementById('dashCoverArt');
                        if (coverArt && track.album && track.album.images.length > 0) {
                            coverArt.src = track.album.images[0].url;
                        }
                    }
                    const progressBar = document.getElementById('dashProgressBar');
                    if (progressBar && state.duration > 0) {
                        progressBar.style.width = ((state.position / state.duration) * 100) + '%';
                    }
                    if (playTrackApiBtn) {
                        playTrackApiBtn.innerHTML = state.paused ? '▶ Stream Track' : '⏸ Pause';
                    }
                });

                player.connect();
            })
            .catch(err => console.log('Spotify SDK initialization failed:', err));
    };

    // --- Play/Pause Button ---
    if (playTrackApiBtn) {
        playTrackApiBtn.addEventListener('click', async () => {
            if (dashPlayerInstance && playTrackApiBtn.innerText.includes('Pause')) {
                dashPlayerInstance.pause(); return;
            }
            if (dashPlayerInstance && playTrackApiBtn.innerText.includes('Stream') && playerTitle.innerText !== 'Recommended Track') {
                dashPlayerInstance.resume(); return;
            }
            if (!currentTrackId) { alert("Please scan your mood first!"); return; }
            try {
                const payload = { track_id: currentTrackId };
                if (webPlayerDeviceId) payload.device_id = webPlayerDeviceId;
                const response = await fetch('/api/play-track', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const resData = await response.json();
                if (!response.ok) alert(resData.error || "Could not play track.");
            } catch (err) {
                console.error("Playback error:", err);
                alert("Could not connect to Spotify.");
            }
        });
    }

    // --- Prev / Next ---
    const dashPrevBtn = document.getElementById('dashPrevBtn');
    const dashNextBtn = document.getElementById('dashNextBtn');
    if (dashPrevBtn) {
        dashPrevBtn.addEventListener('click', () => {
            fetch('/api/player/previous', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ device_id: webPlayerDeviceId })
            });
        });
    }
    if (dashNextBtn) {
        dashNextBtn.addEventListener('click', () => {
            fetch('/api/player/next', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ device_id: webPlayerDeviceId })
            });
        });
    }
});
