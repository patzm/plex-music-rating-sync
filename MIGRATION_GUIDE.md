# Migration Guide: COM to SQLite Database Access

## Overview

This project has been migrated from using Windows COM (Component Object Model) to direct SQLite database access for MediaMonkey integration. This change provides several benefits:

- **No pypiwin32 dependency** - The COM interface is no longer used (the tool still targets Windows, where MediaMonkey runs)
- **Works with MediaMonkey closed** - No need for MediaMonkey to be running
- **Auto-detects the database** - Looks in the standard MediaMonkey 4.x location (MediaMonkey 5.x support is experimental)

## What Changed

### Removed Dependencies
- **pypiwin32** - No longer needed (removed from requirements.txt)
- **win32com.client** - COM interface removed from code

### New Features
- **Auto-detection** - Automatically finds MediaMonkey database at standard locations
- **Manual path option** - New `--db-path` argument for custom database locations
- **Read-only mode** - Opens database in read-only mode by default for safety
- **Better error messages** - Clear feedback when database is not found

### Updated Files
1. **MediaPlayer.py** - Complete rewrite of MediaMonkey class
2. **requirements.txt** - Removed pypiwin32
3. **config.ini.template** - Added db_path option
4. **sync_ratings.py** - Added --db-path argument
5. **docs/mediamonkey_schema.md** - New database schema documentation

## Migration Steps for Users

### 1. Update Dependencies
```bash
pip install -r requirements.txt
```

### 2. Locate Your MediaMonkey Database

The tool will auto-detect your database in these locations:

**MediaMonkey 4.x:**
```
C:\Users\<YourUsername>\AppData\Roaming\MediaMonkey\MM.DB
```

**MediaMonkey 5.x (experimental):**
```
C:\Users\<YourUsername>\AppData\Roaming\MediaMonkey5\MM5.DB
```

To verify, you can:
- Open Windows Explorer
- Type `%APPDATA%\MediaMonkey` in the address bar and look for `MM.DB` (for MM 4.x)
- Or type `%APPDATA%\MediaMonkey5` and look for `MM5.DB` (for MM 5.x)

### 3. Run the Sync Tool

**Basic usage (auto-detection):**
```bash
python sync_ratings.py --server MyPlexServer --username myemail@example.com --token YOUR_TOKEN
```

**With explicit database path:**
```bash
python sync_ratings.py --server MyPlexServer --username myemail@example.com --token YOUR_TOKEN --db-path "C:\Users\YourUsername\AppData\Roaming\MediaMonkey\MM.DB"
```

**Recommended: Test with dry-run first:**
```bash
python sync_ratings.py --server MyPlexServer --username myemail@example.com --token YOUR_TOKEN --dry --log DEBUG
```

### 4. Update Configuration File (Optional)

If using `config.ini`, add the database path:

```ini
server = MyPlexServer
user = myemail@example.com
player = MediaMonkey
db_path = C:\Users\YourUsername\AppData\Roaming\MediaMonkey\MM.DB
token = YOUR_PLEX_TOKEN
```

## Important Notes

### Database Access Modes

**Read-only mode (default):**
- The database is opened read-only when the tool connects
- Reading ratings works while MediaMonkey is running

**Write mode (for updating ratings):**
- Needed to sync ratings from Plex to MediaMonkey (`--reverse`)
- The tool reopens the database with write access on the first rating update
- Close MediaMonkey first, or the update can fail with "database is locked"

### MediaMonkey Version Compatibility

- **MediaMonkey 4.x** - Supported
- **MediaMonkey 5.x** - Experimental and untested. Its database uses a custom `IUNICODE` collation that Python's `sqlite3` does not provide, so some queries may fail with "no such collation sequence". Issue [#23](https://github.com/patzm/plex-music-rating-sync/issues/23) is not confirmed fixed.

### Limitations

Some limitations remain the same:
- MediaMonkey must be installed and configured
- The database must be accessible on the local filesystem
- For writing ratings back to MediaMonkey, the database should not be locked

### Troubleshooting

**Error: "MediaMonkey database not found"**
- Solution: Specify the path manually with `--db-path`
- Check if MediaMonkey is installed
- Verify the database file exists at the expected location

**Error: "Invalid MediaMonkey database: Songs table not found"**
- Solution: Verify the database file is not corrupted
- Try opening MediaMonkey to rebuild the database
- Check if you're pointing to the correct MM.DB file

**Error: "Failed to update rating: database is locked"**
- Solution: Close MediaMonkey application
- Check if another process is accessing the database

## Developer Notes

### Database Schema

See [docs/mediamonkey_schema.md](docs/mediamonkey_schema.md) for complete schema documentation.

### Key Implementation Changes

**Old (COM):**
```python
self.sdb = win32com.client.Dispatch("SongsDB.SDBApplication")
it = self.sdb.Database.QuerySongs(query)
while not it.EOF:
    track = it.Item
    it.Next()
```

**New (SQLite):**
```python
self.conn = sqlite3.connect(db_path)
self.cursor.execute("SELECT * FROM Songs WHERE Rating > 0")
for row in self.cursor.fetchall():
    track = self._row_to_audiotag(row)
```

### Testing Recommendations

1. **Test with dry-run first** - Always use `--dry` flag initially
2. **Verify database path** - Confirm auto-detection finds correct database
3. **Test read operations** - Verify track and playlist reading works
4. **Test write operations** - Close MediaMonkey and test rating updates
5. **Check logs** - Review sync_ratings.log for detailed operation logs

## Rollback Instructions

If you need to revert to the COM-based version:

```bash
# Checkout the previous version
git checkout <previous_commit_hash>

# Reinstall dependencies with pypiwin32
pip install -r requirements.txt
```

## Future Enhancements

Potential improvements enabled by this migration:
- Support for other SQLite-based music players
- Backup and restore functionality
- Direct database optimization tools
- Enhanced reporting and analytics

## Questions or Issues?

If you encounter any problems with the migration:
1. Check the troubleshooting section above
2. Review the logs in `sync_ratings.log`
3. Open an issue on GitHub with:
   - Your MediaMonkey version
   - Database path you're using
   - Error messages from logs
   - Steps to reproduce the issue
