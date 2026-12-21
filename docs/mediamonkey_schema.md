# MediaMonkey Database Schema

## Database Location

**MediaMonkey 4.x:**
- Windows: `%APPDATA%\MediaMonkey\MM.DB`
- Typical path: `C:\Users\<Username>\AppData\Roaming\MediaMonkey\MM.DB`

**MediaMonkey 5.x:**
- Windows: `%LOCALAPPDATA%\MediaMonkey\DB\MM.DB`
- Typical path: `C:\Users\<Username>\AppData\Local\MediaMonkey\DB\MM.DB`

## Key Tables

### Songs Table
Primary table containing all track metadata.

```sql
CREATE TABLE Songs (
    ID INTEGER PRIMARY KEY,
    SongTitle TEXT,
    Artist TEXT,          -- Can be NULL or empty
    Album TEXT,           -- Can be NULL or empty
    AlbumArtist TEXT,
    TrackNumber INTEGER,
    Rating INTEGER,       -- Range: 0-100 (MediaMonkey internal scale)
    SongPath TEXT,        -- Full file path
    FileLength INTEGER,
    Bitrate INTEGER,
    DateAdded INTEGER,    -- Unix timestamp
    PlayCounter INTEGER,
    LastTimePlayed INTEGER,
    Genre TEXT,
    Year INTEGER,
    Comment TEXT
    -- ... additional columns
);
```

### Playlists Table
Contains playlist metadata.

```sql
CREATE TABLE Playlists (
    IDPlaylist INTEGER PRIMARY KEY,
    PlaylistName TEXT,
    ParentPlaylist INTEGER,  -- Foreign key to parent playlist, -1 for root
    isAutoPlaylist INTEGER,  -- 0 = manual, 1 = auto-generated
    QueryData TEXT,          -- SQL query for auto-playlists
    PlaylistType INTEGER
    -- ... additional columns
);
```

### PlaylistSongs Table
Junction table linking playlists to songs.

```sql
CREATE TABLE PlaylistSongs (
    IDPlaylistSong INTEGER PRIMARY KEY,
    IDPlaylist INTEGER,     -- Foreign key to Playlists.IDPlaylist
    IDSong INTEGER,         -- Foreign key to Songs.ID
    SongOrder INTEGER       -- Order of song in playlist
);
```

## Query Examples

### Get all rated tracks:
```sql
SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath
FROM Songs
WHERE Rating > 0;
```

### Get track by ID:
```sql
SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath
FROM Songs
WHERE ID = ?;
```

### Search by title:
```sql
SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath
FROM Songs
WHERE SongTitle = ?;
```

### Get all playlists (excluding auto-playlists):
```sql
SELECT IDPlaylist, PlaylistName, ParentPlaylist, isAutoPlaylist
FROM Playlists
WHERE isAutoPlaylist = 0
ORDER BY PlaylistName;
```

### Get tracks in a playlist:
```sql
SELECT s.ID, s.SongTitle, s.Artist, s.Album, s.TrackNumber, s.Rating, s.SongPath, ps.SongOrder
FROM Songs s
INNER JOIN PlaylistSongs ps ON s.ID = ps.IDSong
WHERE ps.IDPlaylist = ?
ORDER BY ps.SongOrder;
```

### Get child playlists:
```sql
SELECT IDPlaylist, PlaylistName, ParentPlaylist, isAutoPlaylist
FROM Playlists
WHERE ParentPlaylist = ?
ORDER BY PlaylistName;
```

### Update track rating:
```sql
UPDATE Songs
SET Rating = ?
WHERE ID = ?;
```

## Notes

1. **Rating Scale:** MediaMonkey uses 0-100 internally, which needs to be normalized to 0-1 for this project
2. **Empty Albums:** MediaMonkey may use NULL or empty string for tracks without albums
3. **Case Sensitivity:** SQLite is case-insensitive by default for ASCII characters
4. **Transactions:** Always use transactions when updating to prevent corruption
5. **File Locking:** MediaMonkey may lock the database when running; consider read-only access or ensure MM is closed
6. **Schema Variations:** Schema may vary slightly between MediaMonkey versions
