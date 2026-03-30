# win-ifs

Mount your iPad (or iPhone) as a Windows drive letter — no iTunes required.

**win-ifs** uses [WinFSP](https://winfsp.dev/) and [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) to expose your iOS device's filesystem as a native Windows volume (default: `X:`). Files appear in Explorer, work with drag-and-drop, and are accessible from any app that uses file paths.

## Features

- Mounts as a real drive letter — works in Explorer, CLI, and any app
- Access the full AFC filesystem (photos, media, DCIM, etc.)
- Browse and copy app documents via the virtual `IFsApps\` folder (apps with **Files Sharing** enabled)
- Auto-mounts when you plug in, auto-unmounts when you unplug
- No iTunes, no iCloud, no proprietary GUI

## Requirements

- Windows 10/11
- [WinFSP](https://winfsp.dev/rel/) installed
- Python 3.10+
- A cable and an iOS device (trusted on the device)

## Installation

```bash
pip install -r requirements.txt
```

Clone or download this repo, then run:

```bash
python ifs.py
```

Plug in your iPad/iPhone and trust the computer when prompted. The drive mounts automatically as `X:`.

## App Documents

Apps that have **Files** sharing enabled appear under `X:\IFsApps\<AppName>\`. For example:

```
X:\IFsApps\VLC\           ← VLC media files
X:\IFsApps\GoodNotes 5\   ← GoodNotes documents
```

You can copy files in and out of these folders directly in Explorer.

## Changing the Drive Letter

Edit the `MOUNT_POINT` constant near the bottom of `ifs.py`:

```python
MOUNT_POINT = "Y:"  # change to any free drive letter
```

## Limitations

- Read-only for now (write support is planned)
- One device at a time
- Requires the device to remain trusted (unlocked at least once per session)

## License

MIT
