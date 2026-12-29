# plex-music-rating-sync
Plex Agents do not read music ratings when importing music files.
This makes sense from a server-side-of-view.
You don't want all users to have the same ratings or playlists.
Every user should be able to set his / her own ratings and collect his favorite songs in playlists.

This project aims to provide a simple sync tool that synchronizes the track ratings and playlists with a specific PLEX user account and server.

## Features
* synchronize: track ratings, playlists (including automatic ones)
* supported local media players: [MediaMonkey](http://www.mediamonkey.com/)
* dry run without applying any changes
* finds the same track by its file (name, size and folder), or by its tags if the players do not share the files
* automatically or manually resolve conflicting track ratings
* logging

## Requirements
* Windows
* [MediaMonkey](http://www.mediamonkey.com/) v4.x or v5.x (including 2024). Writing ratings to v5.x with `--reverse`, and automatic playlists with v4.x, are untested.
* _Plex Media Server_ (PMS)
* Python 3.10 or higher with packages:
    * [PlexAPI](https://pypi.org/project/PlexAPI/) v4.18.3 or newer
    * [ConfigArgParse](https://pypi.org/project/ConfigArgParse/)

## Installation

1. Clone this repository
   `git clone git@github.com:patzm/plex-music-rating-sync.git`
2. `cd plex-music-rating-sync`
3. Install all requirements
   `pip install -r requirements.txt`

## How to run
The main file is `sync_ratings.py`.

**Note:** The tool reads MediaMonkey's SQLite database directly. Close MediaMonkey while syncing ratings back to it (`--reverse`), or the database may be locked.

Usage description:
*Note: default values of command line arguments can be provided in `config.ini`, see [Configuration file](#configuration-file)*
```
usage: sync_ratings.py [-h] [--dry] [--reverse] [--skip-playlists [NAME ...]] [--include-unrated [STARS]] [--log LOG] [--passwd PASSWD] [--token TOKEN]
                       [--sync ITEM] [--player PLAYER] [--db-path DB_PATH] --server SERVER --username USERNAME

Synchronizes ID3 music ratings with a Plex media-server

required arguments:
  --server SERVER      The name of the plex media server
  --username USERNAME  The plex username
  
optional arguments:
  -h, --help           show this help message and exit
  --dry                Does not apply any changes
  --reverse            Reverses ratings synchronization from Plex to local player 
  --sync               Selects which items to sync: one or more of: tracks, playlists [default is tracks]
  --skip-playlists [NAME ...]
                       Names of playlists that are not synchronized
  --include-unrated [STARS]
                       Also rates tracks in Plex that have no rating in either player, with this many stars [default is 0.5]
  --log LOG            Sets the logging level
  --passwd PASSWD      The password for the plex user. NOT RECOMMENDED TO USE!
  --token TOKEN        Plex API token.  See https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/ for information on how to find your token
  --player PLAYER      Media player to synchronize with Plex [default is MediaMonkey]
  --db-path DB_PATH    Path to the MediaMonkey database. Auto-detected under %APPDATA% if not specified (most recently modified one if there are several).
```
Start the synchronization:
`./sync_ratings.py --server <server_name> --username <my@email.com|user_name>`

The tool will automatically detect your MediaMonkey database location. If needed, specify it manually (MediaMonkey 4.x location shown):
`./sync_ratings.py --server <server_name> --username <my@email.com|user_name> --db-path "C:\Users\YourName\AppData\Roaming\MediaMonkey\MM.DB"`

Using the `--dry` flag in combination with `--log DEBUG` is recommended to see what changes will be made.

Messages are also written to `sync_ratings.log` in the folder you run the tool from. Each run replaces the log of the previous one.

### Configuration file
To avoid typing the same arguments every time, copy `config.ini.template` to `config.ini` and fill in the values you need:
```ini
server = YourPlexServerName
username = your@email.com
token = YOUR_PLEX_TOKEN
```
Then run `python sync_ratings.py` in the same folder. Arguments on the command line take precedence. Keep `config.ini` private, because the token gives access to your Plex account.

### Playlists
With `--sync playlists`, playlists in Plex are made identical to those in MediaMonkey, including the order. **Earlier versions only added tracks; now tracks are also removed from playlists in Plex.** Use `--dry` first to see which playlists would change.

Automatic playlists are read from the media server (UPnP/DLNA) of MediaMonkey, because the database only contains their rules. MediaMonkey has to be running on this computer, with a media server enabled in _Tools > Options > Media Sharing_ that shares the playlists. Otherwise they are skipped with a warning, and those in Plex stay as they are. If an automatic playlist is in random order, only its tracks are made identical, not their order.

Three playlists that MediaMonkey creates itself are not synchronized by default: the random selections _Favorites - 1 Audio CD Worth (74 min)_ and _Favorites - 1 MP3 CD Worth (650 MB)_, and _Accessible Tracks_. Use `--skip-playlists` followed by names to skip those instead of the default ones, or without a name to synchronize all. In `config.ini`, write `skip_playlists = [Name 1, Name 2]`.

* Tracks that you added to such a playlist in Plex only are removed from it. This applies to every Plex playlist with the same name as one in MediaMonkey.
* Tracks that are not in Plex, or can not be matched with a track there, are left out with a warning. They are also removed from the playlist in Plex if they are in it.
* If a playlist is empty in MediaMonkey, or deleted or renamed there, the one in Plex stays as it is.
* If several playlists have the same name, only the first one with tracks is synchronized.

### Unrated tracks
Tracks without a rating are skipped by default. With `--include-unrated`, those that have no rating in Plex either get half a star there, or the number of stars you specify, for example `--include-unrated 2`.
Existing ratings are never changed by this option, and MediaMonkey is not changed. A track you rated with zero stars in MediaMonkey counts as rated and is skipped.

**Note:** Plex can not tell these ratings from your own, so the tool remembers them in `default_ratings.json` in the folder you run it from. A later sync with `--reverse` skips them, unless you changed the rating in Plex. Keep this file, otherwise they are copied to MediaMonkey. That also happens to ratings added by versions that did not have this file yet. If you rate the track in MediaMonkey afterwards, it is reported as a conflict.

### Scheduled runs
To synchronize playlists regularly, create a basic task in the Windows Task Scheduler that starts a program:

* Program: the full path of `python.exe`
* Arguments: `sync_ratings.py --sync playlists`
* Start in: the folder of this repository, so that `config.ini` is found

MediaMonkey has to be running at that time for automatic playlists. Synchronizing ratings is less suited for this, because the tool stops and asks what to do if there are conflicting ratings.

## Current issues
* the [PlexAPI](https://pypi.org/project/PlexAPI/) seems to be only working for the administrator of the PMS.
* playlist synchronization from Plex to local player not implemented

## Common problems
* **"MediaMonkey database not found":** specify the file with `--db-path`. It is usually `%APPDATA%\MediaMonkey\MM.DB` (v4.x) or `%APPDATA%\MediaMonkey5\MM5.DB` (v5.x).
* **"database is locked" with `--reverse`:** close MediaMonkey and run the tool again.

## Potential next features
With the current state I have completed all functionality I desired to have.
Consequently I will *not* continue development unless you request it.
I welcome anyone to join the development of this little cmd-line tool.
Just open a [new issue](https://github.com/patzm/plex-music-rating-sync/issues/new), post a pull request, or ask me to give you permissions for the repository itself. 

These are a few ideas I have for features that would make sense:

* setup routine
* bi-directional sync
* parallelization
* better user-interaction with nicer dialogs
* iTunes synchronization?

## References
[PlexAPI](https://pypi.org/project/PlexAPI/) simplifies talking to a _PMS_. 

The structure of the code is described in [ARCHITECTURE.md](ARCHITECTURE.md).

This project reads and writes MediaMonkey's SQLite database directly.
The parts it uses are described in [docs/mediamonkey_schema.md](docs/mediamonkey_schema.md).
