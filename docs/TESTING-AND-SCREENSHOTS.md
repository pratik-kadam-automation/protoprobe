# Hidden testing, screenshots, and the developer tool

How work on ProtoProbe is tried and pictured without windows popping up on the user's screen, and how the owner opens the records copies lock for him.
Windows only. No client names, sites, IPs or tags belong in this file.

## Why hidden

ProtoProbe is a Tkinter app: running it or screenshotting a screen normally opens a window. During development that must not appear on the engineer's
(or the owner's) screen. The answer is a **second Windows desktop that is never shown**: a window opened there is fully alive and can be photographed,
but no one sees it.

## Run something hidden -- `tools/hidden_run.py`

Makes a desktop with `CreateDesktopW`, starts the command attached to it, waits (15 min cap), and writes the command's output to a log file.

    python tools/hidden_run.py <log file> <working dir> <command> [args...]

Example, run one test module hidden:

    python tools/hidden_run.py test.log . python -m unittest tests.test_connector

The app's own test suite is plain `python -m unittest`; `hidden_run.py` is only needed for tests that open a real window.

## Take a screenshot -- `tools/screenshot.py`

`capture(window, path)` writes a PNG of any Tk window using `PrintWindow` with `PW_RENDERFULLCONTENT`, which paints even a window on a desktop that is
never shown. Run it through `hidden_run.py`:

    python tools/hidden_run.py shot.log . python tools/screenshot.py dashboard out\home.png

The first argument is the screen name (as `App.show_screen` knows it); the second is the PNG to write. For a screen that needs data first (a loaded
log, a connected simulator), write a short driver that builds that state and then calls `capture(app, path)` -- keep such drivers out of the repo if
they would carry client data.

### The black-picture catch (this is the protection working)

A real ProtoProbe **without an `admin` licence** leaves every window out of screen capture (`app_licence.block_capture`, `SetWindowDisplayAffinity`
`WDA_EXCLUDEFROMCAPTURE`). So a screenshot of it comes out **black**. That is the anti-screenshot protection doing its job against exactly this kind
of tool. To get a real picture you need one of:

- the **source with an admin licence** (the owner's own build), or
- for a developer shot only, turn the block off for that run: `app_licence.block_capture = lambda *a, **k: None`.

Both need the source code. A customer's installed copy can do neither, so customers cannot photograph their own ProtoProbe windows this way.

## Open the records the app locks for the owner -- `tools/developer_tool.py`

Field laptops seal usage, the AI log and the connection reports so that **only the owner's key** opens them (see `PROTECTION.md`, section 3).

    python tools/developer_tool.py new-key --key E:\protoprobe-developer-key.pem      once; asks for a password; best on a USB stick, second copy kept safe
    python tools/developer_tool.py open RECORD.txt --key E:\protoprobe-developer-key.pem   shows which copy made it, then the text

`new-key` writes the public half into `developer_key.py` (committed) and keeps the private half in the file named, password-locked and never in the repo.
Until `new-key` is run, `developer_key.PUBLIC_KEY` is empty and records are not sealed -- they wait under the ordinary file lock instead.
