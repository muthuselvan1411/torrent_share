# Testing File Transfer Guide

## Setup Backend on Laptop

1. **Start the tracker** (from torrent directory):

```powershell
uvicorn backend.tracker:get_app --reload --host 0.0.0.0 --port 8080
```

2. **Create a torrent** for any file:

```powershell
python -m backend.cli create-torrent "path\to\your\file.mp4" --output test.mtorrent
```

## Testing from Mobile App

### Test 1: Backend Connectivity

1. Open the app on your phone
2. On home screen, tap "Test Backend Connection"
3. Should show "✓ Backend connected!" if laptop and phone are on same WiFi

### Test 2: Sending File from Phone

1. Tap "Send a file"
2. Select any file from your phone
3. The app will create a .mtorrent and start seeding
4. On your laptop, use the .mtorrent to download:

```powershell
python -m backend.cli download "phone-generated.mtorrent" --output downloads/
```

### Test 3: Receiving File on Phone

1. On laptop, create a .mtorrent (see step 2 above)
2. Transfer the .mtorrent to phone (via USB, email, etc.)
3. In app, tap "Receive a file"
4. Select the .mtorrent file
5. Download should start

## Troubleshooting

**Backend not connecting:**

- Verify both devices on same WiFi network
- Check firewall allows port 8080
- Verify laptop IP is 192.168.1.45 (or update backend_service.dart)

**File picker shows no files:**

- Check storage permissions granted
- Try different file locations (Downloads, Pictures, etc.)

**Transfer fails:**

- Ensure tracker is running on laptop
- Check phone can reach laptop IP:port
- Verify .mtorrent file is valid
