"""Update a playlist in iTunes for Windows through its COM interface."""

import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import mutagen

from yt_music_dl.core.apple_files import discard_copies, importable
from yt_music_dl.core.metadata import embedded_cover

_ID = "itunes:"

# All values arrive in a JSON file. Titles and paths are never part of the script.
_SCRIPT = r"""
param([string]$Request, [string]$Response)
$ErrorActionPreference = 'Stop'
$data = Get-Content -LiteralPath $Request -Raw -Encoding UTF8 | ConvertFrom-Json
$app = New-Object -ComObject iTunes.Application
$library = $app.LibraryPlaylist

$owned = @{}
$lists = $app.LibrarySource.Playlists
for ($i = 1; $i -le $lists.Count; $i++) {
    $item = $lists.Item($i)
    if ($item.Kind -eq 2 -and $item.SpecialKind -eq 0 -and -not $item.Smart) {
        if ($owned.ContainsKey($item.Name)) { $owned[$item.Name] = $null }
        else { $owned[$item.Name] = $item }
    }
}
$name = $data.name
if ($data.fresh) {
    $n = 2
    while ($owned.ContainsKey($name)) { $name = "$($data.name) ($n)"; $n++ }
}
$key = if ($data.saved -and $owned.ContainsKey($data.saved)) { $data.saved } else { $name }
if ($owned.ContainsKey($key)) {
    $target = $owned[$key]
    if ($null -eq $target) { throw 'Multiple iTunes playlists have this name.' }
    if ($key -ne $name -and $key -eq $data.previous -and -not $owned.ContainsKey($name)) {
        $target.Name = $name
    } else { $name = $key }
} else { $target = $app.CreatePlaylist($name) }

$present = @{}
$tracks = $target.Tracks
for ($i = 1; $i -le $tracks.Count; $i++) {
    $present[[string]$tracks.Item($i).TrackDatabaseID] = $true
}

function Find-Song($song) {
    $found = $library.Search($song.title, 5)
    if ($null -eq $found) { return $null }
    for ($i = 1; $i -le $found.Count; $i++) {
        $t = $found.Item($i)
        if ($t.Kind -eq 1 -and $t.Name -eq $song.title -and $t.Artist -eq $song.artist -and
            [Math]::Abs($t.Duration - $song.seconds) -le 2 -and $t.Location) { return $t }
    }
    return $null
}

$added = 0
$used = @()
foreach ($song in $data.songs) {
    $track = Find-Song $song
    if ($null -eq $track) {
        $status = $library.AddFile($song.path)
        $deadline = (Get-Date).AddSeconds(120)
        while ($null -ne $status -and $status.InProgress) {
            if ((Get-Date) -gt $deadline) { throw "iTunes timed out importing $($song.title)" }
            Start-Sleep -Milliseconds 100
        }
        if ($null -ne $status -and $null -ne $status.Tracks -and $status.Tracks.Count -gt 0) {
            $track = $status.Tracks.Item(1)
        } else { $track = Find-Song $song }
        if ($null -eq $track) { throw "iTunes could not import $($song.title)" }
    }
    if ($song.cover -and $track.Artwork.Count -eq 0) {
        [void]$track.AddArtworkFromFile($song.cover)
    }
    $used += [string]$track.Location
    $id = [string]$track.TrackDatabaseID
    if (-not $present.ContainsKey($id)) {
        [void]$target.AddTrack($track)
        $present[$id] = $true
        $added++
    }
}
$total = $target.Tracks.Count
if ($total -lt $present.Count) { throw 'iTunes did not retain a playlist entry.' }
$json = @{ added = $added; total = $total; name = $name; used = @($used) } | ConvertTo-Json
[IO.File]::WriteAllText($Response, $json, (New-Object Text.UTF8Encoding $false))
"""


def _song_request(path: Path, image: Path) -> dict[str, str | int]:
    """Prepare an iTunes song record and stage its cover beside the request."""
    audio = mutagen.File(path, easy=True)
    if not audio or not audio.get("title") or not audio.get("artist"):
        raise ValueError(f"Missing title or artist on {path.name}")
    cover = embedded_cover(path)
    if cover:
        image.write_bytes(cover)
    return {
        "path": str(path.resolve()),
        "title": audio["title"][0],
        "artist": audio["artist"][0],
        "seconds": round(audio.info.length),
        "cover": str(image) if cover else "",
    }


def update_itunes_playlist(
    name: str,
    paths: list[Path],
    music_id: str = "",
    previous_name: str = "",
    *,
    lyrics: bool = False,
) -> tuple[int, int, str]:
    """Return the number added, playlist size and a saved ID. Lyrics travel inside the files."""
    if not paths or not name:
        raise ValueError("iTunes requires a playlist title and at least one song")
    files = importable(paths)
    with TemporaryDirectory(prefix="itunes-") as directory:
        root = Path(directory)
        songs = [_song_request(path, root / f"{index}.jpg") for index, path in enumerate(files)]
        request, response, script = root / "request.json", root / "response.json", root / "add.ps1"
        request.write_text(
            json.dumps(
                {
                    "name": name,
                    "saved": music_id.removeprefix(_ID) if music_id.startswith(_ID) else "",
                    "previous": previous_name,
                    "fresh": music_id == "new",
                    "songs": songs,
                }
            ),
            encoding="utf-8",
        )
        script.write_text(_SCRIPT, encoding="utf-8-sig")
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
            + ["-File", str(script), "-Request", str(request), "-Response", str(response)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=max(180, 10 * len(songs)),
        )
        if result.returncode or not response.is_file():
            raise RuntimeError(result.stderr.strip()[:500] or "iTunes import failed")
        data = json.loads(response.read_text(encoding="utf-8"))
    discard_copies(
        {path: Path(p) if p else None for path, p in zip(files, data["used"], strict=True)}
    )
    return data["added"], data["total"], _ID + data["name"]
