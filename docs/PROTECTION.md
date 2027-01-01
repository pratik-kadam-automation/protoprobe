# ProtoProbe protection (design notes)

How ProtoProbe keeps its records private and makes its own code hard to read. Kept here so the plan is not lost between sessions.
No client names, sites, IPs or tags belong in this file (the repo is public until made private).

## 1. Records are sent, then deleted (built, branch `locked-files`)

The usage history, the AI connector log and the connection reports are **sent to the company dashboard and then deleted from the laptop**
(`usage_log.History.take`, `Sender._put_away`). With no connection they wait on the laptop, locked. So a field laptop holds as little as possible.

## 2. Files on the laptop are locked (built)

`locked.py` encrypts ProtoProbe's own files with **Windows DPAPI** for that Windows user on that laptop, with a word of ProtoProbe on top:
workspace, saved jobs, tags, prefs, visit progress, the drop-box pass, the AI connector key, and the record files while they wait.

- Another Windows user cannot open them at all. An AI assistant's sandbox runs as another user, so it is shut out. Tested.
- A program running as the **same** Windows user sees only scrambled text. A skilled person there could still take the word out of the
  source and ask Windows the same question, so this is a strong hurdle, not a wall. Making the repo private and compiling (section 4) raise it.
- `File > Save workspace as` stays readable on purpose, so a workspace can be carried to another laptop.

## 3. Records only the owner can open (built)

`sealed.py` locks each record so that **only the owner's key** opens it, even though ProtoProbe wrote it:

- A fresh random key per record (X25519 + HKDF + ChaCha20-Poly1305). ProtoProbe cannot open a record again. No steady key to steal, so
  "rotate the key" is already beaten for records.
- Each record is signed by that copy (Ed25519). A short **fingerprint** tells one copy's records from another's; the machine ID on its
  licence says which copy that is. So an unknown record can still be traced to the copy that made it.
- The owner opens records with `tools/developer_tool.py open RECORD --key <private key>`. The public half goes in `developer_key.py`; it is
  EMPTY until the owner runs `developer_tool.py new-key`. The private key never goes in the repo, is password-locked, and is best on a USB stick.
- Daily files (jobs, tags) are NOT sealed this way: ProtoProbe must open them every day, so they use the steady DPAPI lock of section 2.

## 4. Making the program itself hard to read (planned)

The strongest first, each a separate step:

1. **Keep the most secret logic out of the download.** It cannot be cracked if it is not there.
2. **Lock the valuable parts to the licence.** Meter lists, device catalogs and checks encrypted, opened only by a valid licence for that PC.
3. **Compile with Nuitka** (free). The exe then holds machine code, not the readable Python it ships today (today every `.py` is inside the exe).
   Nuitka downloads its own C compiler (winlibs gcc). NOTE: gcc 15.3 had a broken header; use the newer one. Try one module before the whole app.
4. **Make the GitHub repo private** (after the real tests). Hiding the exe means little while the source is public.
5. **Sign the exe** with a paid certificate, later: Windows shows the maker's name and a changed copy loses the signature.

Honest limit: nothing here is uncrackable; even big games are cracked. The goal is to cost an ordinary engineer or an on-laptop AI enough
time and skill that they do not simply open and read it.

## 5. Screenshots of the window (built, earlier)

Without an `admin` licence every ProtoProbe window is left out of screen capture (`app_licence.hide_from_capture`, `SetWindowDisplayAffinity`
`WDA_EXCLUDEFROMCAPTURE`): it records as black. Not the browser-based Lab window, not native message boxes. A camera pointed at the screen
still sees it. The owner's own laptop uses an `admin` licence so he can take screenshots.

## 6. Licence and trial (built, earlier)

`app_licence.py` + `licence_key.py`: a 15-day trial (`TRIAL_DAYS`), then one signed licence file per PC, checked offline, clock cannot go back.
After the trial a box blocks start (Copy machine ID / Load licence file / Quit); a running session is not cut off. The owner signs his own PC
with `licence_tool.py sign this --days 0 --admin`.

The start date is kept in THREE places so reinstalling does not restart the trial: two marker files (`%APPDATA%\ProtoProbe`, `%LOCALAPPDATA%\pp-runtime`)
and the registry (`HKCU\Software\ProtoProbe`, `RegMarker`). All three must be wiped to get another trial, and that still never unlocks the paid version:
the licence is tied to the Windows machine ID, which survives a reinstall.
