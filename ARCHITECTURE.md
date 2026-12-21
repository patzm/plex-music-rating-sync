# Architecture Summary - Plex Music Rating Sync

## Project Overview

**Plex Music Rating Sync** is a Python-based synchronization tool that bridges the gap between local media players (specifically MediaMonkey) and Plex Media Server. Since Plex doesn't import music ratings from ID3 tags (by design, to maintain per-user preferences), this tool enables users to synchronize their personal music ratings and playlists between their local library and their Plex account.

### Purpose
- Synchronize track ratings between MediaMonkey and Plex
- Synchronize playlists (non-auto-generated) between systems
- Support bidirectional sync (local ↔ Plex)
- Provide conflict resolution for rating discrepancies
- Offer dry-run mode for safe testing

---

## High-Level Architecture

```
┌─────────────────┐           ┌──────────────────┐
│   MediaMonkey   │           │   Plex Server    │
│  (Local Player) │           │  (Remote Player) │
└────────┬────────┘           └────────┬─────────┘
         │                             │
         │ SQLite (MM.DB)              │ PlexAPI
         │                             │
    ┌────▼─────────────────────────────▼────┐
    │         MediaPlayer (Abstract)        │
    │  - connect()                          │
    │  - search_tracks()                    │
    │  - read_playlists()                   │
    │  - update_track_rating()              │
    │  - create_playlist()                  │
    └───────────────┬───────────────────────┘
                    │
         ┌──────────┴──────────┐
         │                     │
    ┌────▼────────┐    ┌───────▼──────┐
    │ MediaMonkey │    │  PlexPlayer  │
    │  (Concrete) │    │  (Concrete)  │
    └─────────────┘    └──────────────┘
                    │
         ┌──────────┴──────────┐
         │                     │
    ┌────▼───────┐    ┌────────▼────────┐
    │ TrackPair  │    │  PlaylistPair   │
    │ (SyncPair) │    │   (SyncPair)    │
    └────────────┘    └─────────────────┘
                    │
              ┌─────▼──────┐
              │  PlexSync  │
              │   (Main)   │
              └────────────┘
```

---

## Core Components

### 1. **Entry Point: `sync_ratings.py`**
- Main executable script that orchestrates the entire synchronization process
- Parses command-line arguments and configuration files
- Instantiates `PlexSync` class to manage the sync operation
- Supports configuration via:
  - Command-line arguments
  - `config.ini` file
  - Interactive prompts (for password)

**Key Responsibilities:**
- CLI argument parsing (ConfigArgParse)
- Logging setup (file + console)
- Execution flow control

---

### 2. **Sync Orchestrator: `PlexSync` class**
Located in [sync_ratings.py](sync_ratings.py)

**Responsibilities:**
- Manages the overall synchronization workflow
- Determines sync direction (local → Plex or Plex → local)
- Handles track rating synchronization
- Handles playlist synchronization
- Manages conflict resolution
- Coordinates source and destination players

**Key Methods:**
- `sync()` - Main synchronization orchestrator
- `sync_tracks()` - Synchronizes track ratings
- `sync_playlists()` - Synchronizes playlists
- `setup_logging()` - Configures multi-handler logging system

---

### 3. **Player Abstraction: `MediaPlayer.py`**
Defines the abstract interface and concrete implementations for media players.

#### **Abstract Base Class: `MediaPlayer`**
Provides a unified interface for all media players with:
- Connection management
- Track search capabilities
- Metadata reading/writing
- Playlist operations
- Rating normalization (converts between different rating scales)

#### **Concrete Implementations:**

##### **`MediaMonkey` Class**
- Reads MediaMonkey's SQLite database (`MM.DB`) directly with Python's built-in `sqlite3`
- Auto-detects the database under `%APPDATA%` (v4.x: `MediaMonkey\MM.DB`; v5.x, experimental: `MediaMonkey5\MM5.DB`), or takes `--db-path`
- Opens the database read-only, and reopens it with write access on the first rating update
- Supports:
  - Reading/writing track ratings
  - Reading playlists
  - Searching the music library via SQL queries
  - Handling track metadata
- Not supported yet: creating or updating playlists in MediaMonkey (`create_playlist`, `update_playlist` raise `NotImplementedError`)

##### **`PlexPlayer` Class**
- Interfaces with Plex Media Server using PlexAPI library
- Connects via MyPlexAccount authentication
- Supports:
  - Track search by artist/title
  - Rating updates (normalized to 0-10 scale)
  - Playlist management
  - Music library section access

**Rating Normalization:**
- MediaMonkey: 0-100 scale
- Plex: 0-10 scale
- Internal: 0-1 normalized scale for consistency

---

### 4. **Synchronization Logic: `sync_pair.py`**

#### **`SyncPair` (Abstract Base Class)**
Defines the contract for pairing and synchronizing items between source and destination.

#### **`SyncState` Enum**
Represents the synchronization status:
- `UNKNOWN` - Initial state
- `UP_TO_DATE` - No sync needed
- `NEEDS_UPDATE` - One-way update required
- `CONFLICTING` - Both sides have different ratings
- `ERROR` - Sync failed

#### **`TrackPair` Class**
Manages synchronization of individual tracks:

**Matching Algorithm:**
1. Searches destination for tracks matching artist and title
2. Uses fuzzy string matching (`fuzzywuzzy`) to handle minor differences
3. Calculates similarity scores based on:
   - Artist name similarity
   - Album name similarity (with special handling for empty albums)
   - Title similarity
   - Weighted combination score
4. Selects best match above threshold (configurable, default 30%)

**Conflict Resolution:**
- Automatic mode: Uses newer rating (if timestamps available)
- Manual mode: Prompts user to choose
- Options: keep source, keep destination, average both

**Sync Process:**
1. Match source track with destination candidate
2. Compare ratings
3. Determine sync state
4. Apply updates if needed (unless dry-run)

#### **`PlaylistPair` Class**
Manages playlist synchronization:
- Matches playlists by name
- Syncs track memberships
- Handles nested playlists (parent/child hierarchy)

---

### 5. **Data Models: `sync_items.py`**

#### **`AudioTag` Class**
Lightweight data structure representing track metadata:
- Artist name
- Album name
- Track title
- Rating (normalized)
- Genre
- File path

#### **`Playlist` Class**
Represents a playlist:
- Name (with parent hierarchy support)
- Track list
- Auto-playlist flag (filters out auto-generated playlists)

---

## Data Flow

### Track Rating Synchronization Flow

```
1. User Invokes sync_ratings.py
   ↓
2. PlexSync initialization
   - Parse configuration
   - Set up logging
   - Determine sync direction
   ↓
3. Connect to Players
   - Source player connects (MediaMonkey database or Plex API)
   - Destination player connects
   ↓
4. Search Source Tracks
   - Query all rated tracks from source
   ↓
5. Create TrackPairs
   - For each source track, create a TrackPair
   ↓
6. Matching Phase
   - TrackPair searches destination for matching candidates
   - Uses fuzzy matching algorithm
   - Selects best match above threshold
   ↓
7. Synchronization Decision
   - Compare ratings between source and destination
   - Determine SyncState:
     * UP_TO_DATE → Skip
     * NEEDS_UPDATE → Queue for sync
     * CONFLICTING → Queue for conflict resolution
   ↓
8. Apply Updates
   - For NEEDS_UPDATE tracks: Update destination rating
   - For CONFLICTING tracks: Resolve conflict (auto/manual)
   ↓
9. Logging & Reporting
   - Log all changes to sync_ratings.log
   - Display summary to user
```

### Playlist Synchronization Flow

```
1. Read Playlists from Source
   ↓
2. Filter out auto-generated playlists
   ↓
3. For each playlist:
   - Match playlist by name on destination
   - Compare track memberships
   - Create playlist on destination if needed
   - Add/remove tracks to match source
   ↓
4. Apply changes (unless dry-run)
```

---

## Key Design Patterns

### 1. **Abstract Factory Pattern**
- `MediaPlayer` serves as abstract base
- Concrete implementations (`MediaMonkey`, `PlexPlayer`) provide platform-specific logic
- Allows easy addition of new media players (iTunes, etc.)

### 2. **Strategy Pattern**
- `SyncPair` abstracts synchronization strategy
- Different strategies for tracks (`TrackPair`) vs playlists (`PlaylistPair`)

### 3. **Template Method Pattern**
- `SyncPair` defines skeleton of sync algorithm
- Subclasses implement specific steps (matching, conflict resolution)

### 4. **State Pattern**
- `SyncState` enum tracks synchronization state
- Different behavior based on state

---

## Dependencies

### Core Libraries:
- **PlexAPI** (≥4.5.2) - Plex Media Server communication
- **fuzzywuzzy** - Fuzzy string matching for track matching
- **python-Levenshtein** (optional) - Performance boost for fuzzy matching
- **numpy** - Numerical operations for similarity calculations
- **ConfigArgParse** - Combined config file + CLI argument parsing

### Platform Requirements:
- **Windows OS** (MediaMonkey is a Windows application; auto-detection looks under `%APPDATA%`)
- **MediaMonkey v4.x** (v5.x is experimental and untested: its database uses a custom `IUNICODE` collation that Python's `sqlite3` lacks)
- **Python 3.6+**

---

## Configuration System

### Multi-level Configuration:
1. **config.ini** - Default values
2. **Command-line arguments** - Override config file
3. **Interactive prompts** - For sensitive data (passwords)

### Key Configuration Options:
- `--server` - Plex server name
- `--username` - Plex username
- `--token` - Plex API authentication token
- `--player` - Local media player (default: MediaMonkey)
- `--reverse` - Sync direction (Plex → Local instead of Local → Plex)
- `--dry` - Dry-run mode (no changes applied)
- `--sync` - Items to sync: tracks, playlists, or both
- `--log` - Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)

---

## Logging System

### Multi-handler Architecture:
1. **File Handler** (`sync_ratings.log`)
   - Level: DEBUG (all messages)
   - Format: Explicit (includes function names, line numbers)
   - Encoding: UTF-8

2. **Console Error Handler** (stderr)
   - Level: WARNING and above
   - Format: Explicit
   - Purpose: Alert user to issues

3. **Console Info Handler** (stdout)
   - Level: User-configurable (default INFO)
   - Format: Brief timestamp + message
   - Custom filter for INFO/DEBUG only

---

## Limitations & Known Issues

1. **PlexAPI Admin Requirement:** PlexAPI appears to only work for PMS administrators
2. **Bidirectional Sync:** Not fully implemented (Plex → Local playlists missing)
3. **MediaMonkey Version:** Only v4.x is known to work; v5.x is experimental and untested
4. **Windows Only:** MediaMonkey runs on Windows, and database auto-detection only checks `%APPDATA%`
5. **No MediaMonkey playlist writes:** Plex → MediaMonkey playlist sync is not implemented
6. **Single Player Support:** Currently only MediaMonkey (iTunes planned but not implemented)

---

## Extensibility Points

### Adding New Media Players:
1. Create new class inheriting from `MediaPlayer`
2. Implement abstract methods:
   - `connect()`
   - `search_tracks()`
   - `read_playlists()`
   - `update_track_rating()`
   - `create_playlist()`
   - `read_track_metadata()`
3. Register in `PlexSync.get_player()` factory method

### Adding New Sync Items:
1. Create new data model class (similar to `AudioTag`, `Playlist`)
2. Create new `SyncPair` subclass (similar to `TrackPair`)
3. Implement matching algorithm and sync logic
4. Add option to `--sync` argument parser

---

## Future Enhancement Ideas

- **Setup wizard** - Guided configuration
- **Full bidirectional sync** - Complete Plex → Local implementation
- **Parallelization** - Speed up large library syncing
- **Better UI** - Interactive dialogs instead of CLI
- **iTunes support** - Additional media player
- **Cross-platform** - Linux/macOS support (requires different player integrations)
- **Incremental sync** - Only sync changed items since last run
- **Backup/restore** - Snapshot ratings before sync

---

## Security Considerations

1. **Password Handling:** 
   - Tool recommends using `--token` instead of `--passwd`
   - Passwords not stored in config file
   - Interactive prompt preferred

2. **Token Storage:**
   - Can be stored in config.ini
   - User responsible for securing config file

3. **Database Access:**
   - The MediaMonkey database is opened with the user's own file permissions; no elevation required
   - Read-only by default; writes only happen for rating updates outside `--dry` runs

---

## Performance Characteristics

### Bottlenecks:
1. **Fuzzy Matching:** Computationally expensive for large libraries
   - Mitigated by python-Levenshtein optimization
2. **Network Latency:** Plex API calls over network
3. **Database Locking:** Rating updates can fail with "database is locked" while MediaMonkey is running

### Scalability:
- Designed for personal music libraries (thousands of tracks)
- Not optimized for massive commercial-scale libraries
- Sequential processing (no parallelization yet)

---

## Testing Strategy

**Current State:** No automated tests present

**Recommended Testing:**
1. **Dry-run mode:** Primary safety mechanism
2. **Logging:** Verbose DEBUG mode for validation
3. **Manual verification:** Users verify changes in each system

**Testing Workflow:**
```bash
# Test with dry-run first
./sync_ratings.py --server MyServer --username user@email.com --dry --log DEBUG

# Review log file
cat sync_ratings.log

# Apply changes if satisfied
./sync_ratings.py --server MyServer --username user@email.com
```

---

## Summary

This is a well-structured, single-purpose utility that solves a specific problem: keeping music ratings synchronized between MediaMonkey and Plex. The architecture demonstrates good software engineering practices with:

- **Clean abstraction layers** (MediaPlayer interface)
- **Extensible design** (easy to add new players)
- **Robust error handling** (logging, dry-run mode)
- **Flexible configuration** (config file + CLI)
- **Intelligent matching** (fuzzy string matching for track identification)

The codebase is focused, maintainable, and well-suited for personal use, though there's room for enhancement in testing, bidirectional sync, and cross-platform support.
