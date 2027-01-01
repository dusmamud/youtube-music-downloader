"""Add local files to an ordinary Music playlist via the macOS Music scripting API."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import mutagen

from yt_music_dl.core.apple_files import NATIVE, discard_copies, importable
from yt_music_dl.core.lyrics import embedded_lyrics
from yt_music_dl.core.metadata import embedded_cover
from yt_music_dl.core.playlist import source_id

_LOCAL_FILES = """
on run argv
    set targetID to item 1 of argv
    set rows to ""
    tell application "Music"
        set matches to (every user playlist whose persistent ID is targetID)
        if (count of matches) is 0 then return ""
        set pl to item 1 of matches
        repeat with t in (every file track of pl)
            set fileLocation to get location of t
            if fileLocation is not missing value then
                set filePath to POSIX path of fileLocation
                if filePath contains linefeed or filePath contains return then
                    error "Unsupported line break in file path."
                end if
                set rows to rows & (persistent ID of t) & tab & filePath & linefeed
            end if
        end repeat
    end tell
    return rows
end run
"""


def _local_files(music_id: str) -> dict[str, tuple[str, Path]]:
    """Match copied tracks by embedded source before comparing mutable display tags."""
    if not music_id or music_id == "new":
        return {}
    result = subprocess.run(
        ["/usr/bin/osascript", "-", music_id],
        input=_LOCAL_FILES,
        text=True,
        capture_output=True,
        timeout=120,
        check=True,
    )
    files = {}
    for row in result.stdout.strip("\n").split("\n"):
        if not row:
            continue
        persistent_id, filename = row.split("\t", 1)
        path = Path(filename)
        key = source_id(path)
        if key and key not in files:
            files[key] = (persistent_id, path)
    return files


# Use arguments, never interpolate playlist titles, tags or paths into the script.
# Music may copy imports to its own folder, so the original path alone is not an ID.
_IMPORT = """
on loadText(filePath)
    return read (POSIX file filePath) as «class utf8»
end loadText

on loadArt(filePath)
    return read (POSIX file filePath) as «class JPEG»
end loadArt

on run argv
    set playlistName to item 1 of argv
    set savedID to item 2 of argv
    set oldName to item 3 of argv
    tell application "Music"
        if savedID is "new" then
            set matches to {}
        else if savedID is "" then
            set matches to (every user playlist whose name is playlistName)
        else
            set matches to (every user playlist whose persistent ID is savedID)
        end if
        if (count of matches) > 1 then error "Multiple Music playlists have this name."
        if (count of matches) is 0 then
            set targetList to make new user playlist with properties {name:playlistName}
        else
            set targetList to item 1 of matches
            if smart of targetList or class of targetList is folder playlist then
                error "This is not an ordinary playlist."
            end if
            if savedID is not "" and oldName is not playlistName ¬
                and name of targetList is oldName then
                set name of targetList to playlistName
            end if
        end if
        set addedCount to 0
        set currentIDs to {}
        if (count of tracks of targetList) > 0 then
            set currentIDs to persistent ID of every track of targetList
        end if
        repeat with i from 4 to (count of argv) by 9
            set sourceFile to POSIX file (item i of argv) as alias
            set songName to item (i + 1) of argv
            set singer to item (i + 2) of argv
            set songSeconds to (item (i + 3) of argv) as integer
            set trackRef to missing value
            set sourceID to item (i + 4) of argv
            set albumName to item (i + 5) of argv
            set albumSinger to item (i + 6) of argv
            set artPath to item (i + 7) of argv
            set lyricPath to item (i + 8) of argv
            if sourceID is not "" then
                if currentIDs does not contain sourceID then error "Playlist changed during update."
                set trackRef to first file track of library playlist 1 ¬
                    whose persistent ID is sourceID
                if artPath is "refresh" then
                    refresh trackRef
                else if albumName is not "" then
                    if artPath is "clear" then
                        if (count of artworks of trackRef) is 1 then delete artwork 1 of trackRef
                    else if artPath is not "" then
                        set data of artwork 1 of trackRef to my loadArt(artPath)
                    end if
                    considering case
                        if name of trackRef is not songName then set name of trackRef to songName
                        if artist of trackRef is not singer then set artist of trackRef to singer
                        if album artist of trackRef is not albumSinger then
                            set album artist of trackRef to albumSinger
                        end if
                        if album of trackRef is not albumName then
                            set album of trackRef to albumName
                        end if
                    end considering
                end if
            else
                set candidates to (every file track of library playlist 1 ¬
                    whose name is songName and artist is singer)
                repeat with candidate in candidates
                    set delta to (duration of candidate) - songSeconds
                    if delta > -2 and delta < 2 and location of candidate is not missing value then
                        set trackRef to contents of candidate
                        exit repeat
                    end if
                end repeat
                if trackRef is missing value then
                    set trackRef to add sourceFile to library playlist 1
                    if trackRef is missing value then error "Music could not import " & songName
                end if
            end if
            if lyricPath is not "" then
                set oldText to lyrics of trackRef
                if oldText is missing value or oldText is "" then
                    set lyrics of trackRef to my loadText(lyricPath)
                end if
            end if
            set songID to persistent ID of trackRef
            if currentIDs does not contain songID then
                duplicate trackRef to targetList
                set end of currentIDs to songID
                set addedCount to addedCount + 1
            end if
        end repeat
        set finalIDs to persistent ID of every track of targetList
        repeat with tid in currentIDs
            if finalIDs does not contain (contents of tid) then
                error "Music did not retain a playlist entry."
            end if
        end repeat
        return (addedCount as text) & " " & (count of finalIDs) & " " ¬
            & (persistent ID of targetList)
    end tell
end run
"""


def _track_arguments(
    path: Path,
    existing: dict[str, tuple[str, Path]],
    staging: Path,
    name: str,
    previous_name: str,
    lyrics: bool,
    refresh_tags: bool,
) -> tuple[str, ...]:
    """Prepare one Music script argument group and stage any artwork or lyrics."""
    audio = mutagen.File(path, easy=True)
    if not audio or not audio.get("title") or not audio.get("artist"):
        raise ValueError(f"Missing title or artist on {path.name}")
    text = embedded_lyrics(path) if lyrics else ""
    lyric_path = staging.with_suffix(".txt")
    if text:
        lyric_path.write_text(text, encoding="utf-8")
    pid, location = existing.get(source_id(path), ("", None))
    album = album_artist = artwork = ""
    if location and location.samefile(path):
        artwork = "refresh"
    elif location:
        local = mutagen.File(location, easy=True)
        old_album = local.get("album", [""])[0]
        # Only migrate legacy playlist tags or fill a missing image.
        if refresh_tags or old_album in ("", name, previous_name) or not embedded_cover(location):
            album = audio.get("album", [""])[0]
            album_artist = audio.get("albumartist", audio["artist"])[0]
            cover = embedded_cover(path)
            if cover:
                image = staging.with_suffix(".jpg")
                image.write_bytes(cover)
                artwork = str(image)
            elif old_album in (name, previous_name) and album != old_album:
                artwork = "clear"
    return (
        str(path.resolve()),
        audio["title"][0],
        audio["artist"][0],
        str(round(audio.info.length)),
        pid,
        album,
        album_artist,
        artwork,
        str(lyric_path) if text else "",
    )


def update_music_playlist(
    name: str,
    paths: list[Path],
    music_id: str = "",
    previous_name: str = "",
    *,
    lyrics: bool = False,
    refresh_tags: bool = False,
) -> tuple[int, int, str]:
    """Return the number added, verified playlist size and persistent Music ID."""
    if not paths or not name:
        raise ValueError("Music requires a playlist title and at least one song")
    args = [name, music_id, previous_name]
    existing = _local_files(music_id)
    # Convert only new songs. Existing ones just need their tags compared.
    pending = [p for p in paths if p.suffix not in NATIVE and source_id(p) not in existing]
    converted = dict(zip(pending, importable(pending), strict=True))
    paths = [converted.get(p, p) for p in paths]
    # A private temporary directory avoids exposing lyrics on the command line
    # or exhausting the OS argument limit for longer playlists.
    with TemporaryDirectory(prefix="music-tags-") as directory:
        for index, path in enumerate(paths):
            args.extend(
                _track_arguments(
                    path,
                    existing,
                    Path(directory) / str(index),
                    name,
                    previous_name,
                    lyrics,
                    refresh_tags,
                )
            )

        result = subprocess.run(
            ["/usr/bin/osascript", "-", *args],
            input=_IMPORT,
            text=True,
            capture_output=True,
            timeout=max(90, 5 * len(paths)),
        )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Music import failed")
    added, total, persistent_id = result.stdout.split()
    if converted:
        # Music keeps its own copy only when that preference is on.
        library = _local_files(persistent_id)
        discard_copies(
            {p: library.get(source_id(p) or "", ("", None))[1] for p in converted.values()}
        )
    return int(added), int(total), persistent_id
