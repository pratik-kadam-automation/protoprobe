"""win_ocr.py -- text from scanned drawings and pictures with the text recognition that is part of Windows 10 / 11. Offline: nothing leaves this PC, nothing is installed.
It reads PRINTED text. Handwriting comes out wrong, and a small device number can be misread (X10 as X1O): a hit is a place to look, never proof."""
import os
import re
import subprocess
import tempfile

PICTURES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")

# PowerShell 5.1 can call the Windows PDF renderer and text recognition directly. One line per text line: page, x, y, text.
SCRIPT = r'''
param([string]$Path, [int]$First = 1, [int]$Last = 0, [int]$Width = 3500)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$ext = [System.WindowsRuntimeSystemExtensions].GetMethods()
$asOp = ($ext | ? { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$asAct = ($ext | ? { $_.Name -eq 'AsTask' -and -not $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
function Wait-Op($op, $type) { $t = $asOp.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(); $t.Result }
function Wait-Act($a) { $asAct.Invoke($null, @($a)).Wait() }
[Console]::Out.Flush()
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($engine -eq $null) { throw 'Windows has no text recognition language installed' }
$file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
function Read-Stream($stream, $page) {
  $dec = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bmp = Wait-Op ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $res = Wait-Op ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
  foreach ($l in $res.Lines) { $r = $l.Words[0].BoundingRect; "{0}`t{1:0}`t{2:0}`t{3}" -f $page, $r.X, $r.Y, $l.Text }
  $bmp.Dispose()
}
if ($Path -match '\.pdf$') {
  $pdf = Wait-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
  if ($Last -lt 1 -or $Last -gt $pdf.PageCount) { $Last = $pdf.PageCount }
  "#pages`t" + $pdf.PageCount
  for ($i = $First; $i -le $Last; $i++) {
    $page = $pdf.GetPage($i - 1); $s = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $o = New-Object Windows.Data.Pdf.PdfPageRenderOptions; $o.DestinationWidth = $Width
    Wait-Act ($page.RenderToStreamAsync($s, $o)); Read-Stream $s $i; $page.Dispose(); $s.Dispose(); "#done`t$i"
  }
} else { "#pages`t1"; $s = Wait-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); Read-Stream $s 1; "#done`t1" }
'''


def powershell():
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def available():
    return os.name == "nt" and os.path.isfile(powershell())


def parse(lines):
    """[(page, text), ...] from the script's output; other lines are ignored."""
    out = []
    for line in lines:
        m = re.match(r"^(\d+)\t-?\d+\t-?\d+\t(.*)$", line.rstrip("\r\n"))
        if m and m.group(2).strip():
            out.append((int(m.group(1)), m.group(2).strip()))
    return out


def read(path, first=1, last=0, progress=None, cancelled=None):
    """-> (pages in the file, [(page, text)], error or ""). progress(done page, pages); cancelled() -> True stops the reading (what was read is returned)."""
    if not available():
        return 0, [], "Text recognition needs Windows 10 or newer."
    fd, script = tempfile.mkstemp(suffix=".ps1")
    with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
        f.write(SCRIPT)
    total, kept, stopped = 0, [], False
    errors = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen([powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script, "-Path", os.path.abspath(path),
                                 "-First", str(first), "-Last", str(last)], stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with proc.stdout:
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace")
                if line.startswith("#pages"):
                    total = int(line.split("\t")[1])
                elif line.startswith("#done"):
                    if progress:
                        progress(int(line.split("\t")[1]), total)
                    if cancelled and cancelled():
                        stopped = True
                        proc.kill()
                        break
                else:
                    kept.append(line)
        code = proc.wait()
        errors.seek(0)
        said = errors.read().decode("utf-8", "replace").strip()
        if code and not stopped:
            return total, parse(kept), "Windows could not read it: " + (said.splitlines()[0][:200] if said else f"code {code}")
        return total, parse(kept), ""
    except OSError as exc:
        return total, parse(kept), f"Text recognition did not start: {exc}"
    finally:
        errors.close()
        try:
            os.remove(script)
        except OSError:
            pass
