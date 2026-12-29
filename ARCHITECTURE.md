# Architecture

`sync_ratings.py` is the only file to run. The modules it uses are in the `src` package:

| Module | Purpose |
|---|---|
| `sync_ratings.py` | `PlexSync`: arguments, logging, order of the steps, conflicting ratings |
| `src/MediaPlayer.py` | `MediaPlayer` interface, and its implementations `MediaMonkey` and `PlexPlayer` |
| `src/media_server.py` | Reads automatic playlists from MediaMonkey's media server |
| `src/sync_pair.py` | `TrackPair` and `PlaylistPair`: match an item of one player with the other one, and synchronize it |
| `src/file_index.py` | Finds tracks by their file |
| `src/sync_items.py` | `AudioTag` and `Playlist`: data that does not depend on the player |
| `src/default_ratings.py` | Remembers ratings written by `--include-unrated` |

## Players
Ratings are compared on a scale from 0 to 1. MediaMonkey stores 0 to 100, and Plex 0 to 10.

**MediaMonkey:** the SQLite database is read directly, see [docs/mediamonkey_schema.md](docs/mediamonkey_schema.md). It is opened read-only, and only reopened with write access for the first rating that is written. The database contains only the rules of automatic playlists, so their tracks are requested from the UPnP/DLNA media server of the running MediaMonkey. A list that is not complete is not used.

**Plex:** accessed with [PlexAPI](https://pypi.org/project/PlexAPI/).

## Matching tracks
Tracks are matched by file first:

1. The file name and size are the same.
2. The folder decides between several such files. If size and folder point to different files, tags are used instead.
3. If no file has the same size, the file name and its folder have to be the same, and the title and artist or album have to agree.
4. The titles always have to agree, unless one is missing and the size is the same.

Only the end of the path is compared, so the players may see the files under different roots, like `D:\Music` and `/data/Music`.

If no single track is found, the other player is searched for the title, and the tags of the results are compared with `difflib`. Plex also finds longer titles that contain the searched one, MediaMonkey only the same title. Of the results, only those with the same title are considered, apart from credits such as `(feat. Artist)`; remixes and live versions do not match the original. The artist or album has to agree as well, and the best match needs a score of at least 50 out of 100.

## Ratings
Each pair of tracks gets a `SyncState`. Only tracks that have a rating in the source are synchronized. If the other side has no rating, it is copied there. If both have different ratings, the user chooses which ones to keep, for all tracks or one by one.

## Playlists
Playlists are matched by name and made identical to the source, only in the direction from MediaMonkey to Plex:

1. Missing tracks are added, in parts of 100.
2. Other tracks are removed, but only if the playlist contains at least one of the wanted tracks.
3. Tracks that are out of place are moved, unless the source is in random order.
4. The playlist is read again, and a difference is reported as an error.

A playlist without tracks in MediaMonkey, or one that could not be read, leaves the one in Plex unchanged.

## Errors
If Plex refuses a single rating or playlist, it is logged and counted, and the others continue. If the connection is lost, the remaining ones are skipped.

## Adding a player
Implement the abstract methods of `MediaPlayer` and `connect()`, and add the class to `PlexSync.get_player()`. `--include-unrated` also needs `read_unrated_tracks()`, and automatic playlists need `load_auto_playlists()`.

## Tests
The unit tests need neither MediaMonkey nor Plex:
```bash
python -m unittest discover -t . -s tests
```
