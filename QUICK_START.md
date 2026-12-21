# Quick Start: Testing the SQLite Implementation

## Before You Start

Make sure you have:
1. MediaMonkey v4.x installed (v5.x support is experimental and untested)
2. Python 3.6+ installed
3. A Plex Media Server with music library
4. Your Plex authentication token

## Installation

1. **Update dependencies** (pypiwin32 is now removed):
```bash
pip install -r requirements.txt
```

2. **Verify MediaMonkey database location:**

Open PowerShell or Command Prompt and run:
```powershell
# For MediaMonkey 4.x:
dir "$env:APPDATA\MediaMonkey\MM.DB"

# For MediaMonkey 5.x (experimental):
dir "$env:APPDATA\MediaMonkey5\MM5.DB"
```

If the file exists, the path will be displayed. Copy this path for later use.

## Testing Steps

### Step 1: Dry Run (Recommended First!)

This will show you what would happen without making any changes:

```bash
python sync_ratings.py --server <server_name> --username <user_name> --token <plex_token> --dry --log DEBUG

## actual run
python sync_ratings.py --server <server_name> --username <user_name> --token <plex_token>
```

**What to check:**
- ✅ Database auto-detected successfully
- ✅ Tracks loaded from MediaMonkey database
- ✅ Connection to Plex successful
- ✅ Track matching working
- ✅ No errors in the log

### Step 2: Manual Database Path (if auto-detection fails)

If auto-detection doesn't work, specify the path manually:

```bash
python sync_ratings.py --server "YourPlexServerName" --username "your@email.com" --token "YOUR_PLEX_TOKEN" --db-path "C:\Users\YourName\AppData\Roaming\MediaMonkey\MM.DB" --dry --log DEBUG
```

### Step 3: Live Sync (MediaMonkey → Plex)

Once dry run looks good, do the actual sync:

```bash
python sync_ratings.py --server "YourPlexServerName" --username "your@email.com" --token "YOUR_PLEX_TOKEN" --log INFO
```

**This will:**
- Read ratings from MediaMonkey database
- Match tracks with Plex library
- Update ratings in Plex

### Step 4: Reverse Sync (Plex → MediaMonkey)

To sync ratings FROM Plex TO MediaMonkey:

**Important:** Close MediaMonkey first to avoid database locking!

```bash
python sync_ratings.py --server "YourPlexServerName" --username "your@email.com" --token "YOUR_PLEX_TOKEN" --reverse --log INFO
```

### Step 5: Playlist Sync

Sync playlists from MediaMonkey to Plex:

```bash
python sync_ratings.py --server "YourPlexServerName" --username "your@email.com" --token "YOUR_PLEX_TOKEN" --sync tracks playlists --log INFO
```

## Using Configuration File

Create `config.ini` from the template:

```bash
cp config.ini.template config.ini
```

Edit `config.ini`:
```ini
server = YourPlexServerName
user = your@email.com
player = MediaMonkey
db_path = C:\Users\YourName\AppData\Roaming\MediaMonkey\MM.DB
token = YOUR_PLEX_TOKEN
```

Then run with just:
```bash
python sync_ratings.py
```

## Checking Results

### View Logs
```bash
# View the last 50 lines of the log
Get-Content sync_ratings.log -Tail 50

# Or view entire log
notepad sync_ratings.log
```

### Verify in Plex
1. Open Plex web interface
2. Navigate to your music library
3. Check if track ratings have been updated

### Verify in MediaMonkey (for reverse sync)
1. Open MediaMonkey
2. Check ratings on synced tracks

## Common Issues and Solutions

### Issue: "MediaMonkey database not found"

**Solution:**
```bash
# Find your database manually
dir "$env:APPDATA\MediaMonkey\*.DB" -Recurse
dir "$env:APPDATA\MediaMonkey5\*.DB" -Recurse

# Use --db-path with the correct location
python sync_ratings.py --db-path "C:\Full\Path\To\MM.DB" ...
```

### Issue: "Database is locked"

**Solution:**
- Close MediaMonkey
- Check if other processes are accessing the database:
```powershell
# In PowerShell
Get-Process | Where-Object {$_.ProcessName -like "*Media*"}
```

### Issue: "Invalid MediaMonkey database"

**Solution:**
- Verify the file is actually MM.DB
- Try opening MediaMonkey to ensure database is not corrupted
- Check file size (should be > 0 bytes)

## Expected Output

### Successful Dry Run:
```
[12:34:56] INFO: Connecting to local player MediaMonkey database
[12:34:56] INFO: Found MediaMonkey 4.x database at: C:\Users\...\MM.DB
[12:34:56] INFO: Successfully connected to MediaMonkey database
[12:34:56] INFO: Reading tracks from the MediaMonkey player
[12:34:56] INFO: Found 1234 tracks.
[12:34:56] INFO: Attempting to match 1234 tracks
[12:34:56] INFO: Matched 1200/1234 tracks
[12:34:56] INFO: Running a DRY RUN. No changes will be propagated!
[12:34:56] INFO: Synchronizing 156 matching tracks without conflicts
```

### Successful Live Sync:
```
[12:35:00] INFO: Synchronizing 156 matching tracks without conflicts
[12:35:05] INFO: Updated 156 tracks
```

## Advanced: Database Inspection

If you want to inspect the database directly:

```bash
# Install SQLite command-line tool
# Then open the database:
sqlite3 "C:\Users\YourName\AppData\Roaming\MediaMonkey\MM.DB"

# Run queries:
.tables                    # List all tables
SELECT COUNT(*) FROM Songs;  # Count tracks
SELECT COUNT(*) FROM Songs WHERE Rating > 0;  # Count rated tracks
.exit
```

## Next Steps After Successful Testing

1. ⭐ Star the repository if this works for you!
2. 🐛 Report any issues on GitHub
3. 📝 Share your experience in discussions
4. 🔄 Set up regular syncs (cron/Task Scheduler)

## Automated Sync Setup (Optional)

### Windows Task Scheduler:
1. Open Task Scheduler
2. Create Basic Task
3. Name: "Plex Music Sync"
4. Trigger: Daily (or your preference)
5. Action: Start a program
   - Program: `python`
   - Arguments: `C:\path\to\plex-music-rating-sync\sync_ratings.py`
   - Start in: `C:\path\to\plex-music-rating-sync`


## Getting Help

If you encounter issues:
1. Check [MIGRATION_GUIDE.md](MIGRATION_GUIDE.md) for detailed troubleshooting
2. Review logs in `sync_ratings.log`
3. Open an issue on GitHub with:
   - MediaMonkey version
   - Python version (`python --version`)
   - Error messages
   - Relevant log excerpts

## Success Checklist

- [ ] Dependencies installed successfully
- [ ] Database auto-detected or path specified
- [ ] Dry run completed without errors
- [ ] Tracks matched successfully
- [ ] Live sync updated Plex ratings
- [ ] Reverse sync updated MediaMonkey (if needed)
- [ ] Playlists synced (if needed)
- [ ] No errors in log file

Congratulations! You're now using the improved SQLite-based sync tool! 🎉
