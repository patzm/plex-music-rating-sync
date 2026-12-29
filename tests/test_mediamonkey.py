import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from src.media_server import MediaServerError
from src.MediaPlayer import MediaMonkey, read_only_uri

# Column types, collation and the ParentPlaylist check are copied from real MM4/MM5 databases.
SCHEMA = """
CREATE TABLE Songs (ID INTEGER PRIMARY KEY AUTOINCREMENT, Artist TEXT COLLATE IUNICODE, Album TEXT COLLATE IUNICODE,
	TrackNumber TEXT COLLATE IUNICODE, SongTitle TEXT COLLATE IUNICODE, SongPath TEXT COLLATE IUNICODE, FileLength INTEGER, Rating INTEGER);
CREATE TABLE Playlists (IDPlaylist INTEGER PRIMARY KEY AUTOINCREMENT, PlaylistName TEXT COLLATE IUNICODE,
	ParentPlaylist INTEGER CHECK(ParentPlaylist>=0 AND ParentPlaylist<>IDPlaylist), IsAutoPlaylist INTEGER);
CREATE TABLE PlaylistSongs (IDPlaylistSong INTEGER PRIMARY KEY AUTOINCREMENT, IDPlaylist INTEGER, IDSong INTEGER, SongOrder INTEGER);
"""

REAL_CONNECT = sqlite3.connect


def create_database(path, track_numbers=('1',)):
	os.makedirs(os.path.dirname(path), exist_ok=True)
	conn = sqlite3.connect(path)
	# MediaMonkey registers this collation itself; the code under test has to cope without it
	conn.create_collation('IUNICODE', lambda a, b: (a.lower() > b.lower()) - (a.lower() < b.lower()))
	conn.executescript(SCHEMA)
	for number in track_numbers:
		conn.execute(
			"INSERT INTO Songs (Artist, Album, TrackNumber, SongTitle, SongPath, FileLength, Rating) VALUES ('A', 'B', ?, 'Song', ':\\a.mp3', 1234, 60)",
			(number,))
	conn.executemany("INSERT INTO Playlists VALUES (?, ?, ?, ?)", [(1, 'rock', 0, 0), (2, 'Jazz', 0, 0), (3, 'Live', 1, 0)])
	conn.execute("INSERT INTO PlaylistSongs (IDPlaylist, IDSong, SongOrder) VALUES (3, 1, 0)")
	conn.commit()
	conn.close()


class MediaMonkeyTest(unittest.TestCase):
	def setUp(self):
		directory = tempfile.TemporaryDirectory()
		self.addCleanup(directory.cleanup)
		self.appdata = directory.name
		self.mm4 = os.path.join(self.appdata, 'MediaMonkey', 'MM.DB')
		self.mm5 = os.path.join(self.appdata, 'MediaMonkey5', 'MM5.DB')

	def connect(self, db_path=None):
		player = MediaMonkey()
		with mock.patch.dict(os.environ, {'APPDATA': self.appdata}):
			player.connect(db_path)
		self.addCleanup(lambda: player.conn.close())  # writing replaces the connection
		return player


class DetectDatabaseTest(MediaMonkeyTest):
	def create_both(self, mm4_time, mm5_time):
		for path, modified in ((self.mm4, mm4_time), (self.mm5, mm5_time)):
			create_database(path)
			os.utime(path, (modified, modified))

	def test_uses_mm5_when_it_was_modified_last(self):
		self.create_both(mm4_time=1000, mm5_time=2000)
		self.assertEqual(self.connect().db_path, self.mm5)

	def test_uses_mm4_when_it_was_modified_last(self):
		self.create_both(mm4_time=2000, mm5_time=1000)
		self.assertEqual(self.connect().db_path, self.mm4)

	def test_warns_about_the_database_it_did_not_choose(self):
		self.create_both(mm4_time=1000, mm5_time=2000)
		with self.assertLogs('PlexSync.MediaMonkey', 'WARNING') as logs:
			self.connect()
		self.assertIn(self.mm4, '\n'.join(logs.output))

	def test_explicit_path_wins(self):
		self.create_both(mm4_time=1000, mm5_time=2000)
		self.assertEqual(self.connect(self.mm4).db_path, self.mm4)


class ReadDatabaseTest(MediaMonkeyTest):
	def test_reads_root_and_nested_playlists(self):
		create_database(self.mm4)
		playlists = self.connect(self.mm4).read_playlists()
		self.assertEqual([p.name for p in playlists], ['Jazz', 'rock', 'rock.Live'])
		self.assertEqual([t.title for t in playlists[2].tracks], ['Song'])

	def test_track_numbers_are_integers(self):
		create_database(self.mm4, track_numbers=['1', '07', '3/12', '', None, '?', '(Site.Com)'])
		tracks = self.connect(self.mm4).search_tracks('rating', True)
		self.assertEqual([t.track for t in tracks], [1, 7, 3, 0, 0, 0, 0])

	def test_reads_all_tracks_with_their_files(self):
		create_database(self.mm4, track_numbers=['1', '2'])
		connection = REAL_CONNECT(self.mm4)
		connection.execute('UPDATE Songs SET Rating = -1 WHERE ID = 2')
		connection.commit()
		connection.close()
		player = self.connect(self.mm4)
		tracks = player.read_all_tracks()
		self.assertEqual([t.ID for t in tracks], [1, 2])
		self.assertEqual(player.track_files(tracks[1]), [(':\\a.mp3', 1234)])

	def test_only_tracks_without_a_rating_are_unrated(self):
		create_database(self.mm4, track_numbers=['1', '2', '3', '4'])
		connection = REAL_CONNECT(self.mm4)
		connection.executemany('UPDATE Songs SET Rating = ? WHERE ID = ?', [(-1, 1), (0, 2), (None, 3)])  # 0 is a rating of zero stars
		connection.commit()
		connection.close()
		self.assertEqual([t.ID for t in self.connect(self.mm4).read_unrated_tracks()], [1, 3])


class UpdateRatingTest(MediaMonkeyTest):
	def setUp(self):
		super().setUp()
		create_database(self.mm4)
		self.player = self.connect(self.mm4)
		self.track = self.player.search_tracks('rating', True)[0]

	def test_writes_the_rating(self):
		self.player.update_rating(self.track, 0.8)
		self.assertEqual(self.player.read_track_metadata(self.track).rating, 0.8)
		self.assertEqual(self.player.failed_updates, 0)
		self.assertEqual(self.track.rating, 0.8)

	def test_counts_a_failed_write(self):
		other = sqlite3.connect(self.mm4)
		self.addCleanup(other.close)
		other.execute('BEGIN EXCLUSIVE')
		with mock.patch('src.MediaPlayer.sqlite3.connect', lambda path: REAL_CONNECT(path, timeout=0)):
			self.player.update_rating(self.track, 0.8)
		self.assertEqual(self.player.failed_updates, 1)

	def test_counts_a_track_that_no_longer_exists(self):
		self.track.ID = 999
		self.player.update_rating(self.track, 0.8)
		self.assertEqual(self.player.failed_updates, 1)


class AutoPlaylistTest(MediaMonkeyTest):
	def connect_with_server(self, answers, enabled=1):
		"""The media server answers each playlist GUID with the given song IDs or error"""
		create_database(self.mm5, track_numbers=('1', '2'))
		conn = REAL_CONNECT(self.mm5)
		conn.executescript("""
			ALTER TABLE Playlists ADD COLUMN GUID TEXT;
			ALTER TABLE Playlists ADD COLUMN QueryDataJSON TEXT;
			CREATE TABLE MediaServers (ID INTEGER PRIMARY KEY, Port INTEGER, Enabled INTEGER);
			DELETE FROM Playlists;
		""")
		conn.execute("INSERT INTO MediaServers VALUES (1, 10500, ?)", (enabled,))
		for number, guid in enumerate(answers, 1):
			conn.execute("INSERT INTO Playlists VALUES (?, ?, 0, 1, ?, ?)", (number, guid, guid, '{"sortOrders":[{"field":"title","ascending":true}]}'))
		conn.commit()
		conn.close()
		self.asked = []

		def read_playlist(guid):
			self.asked.append(guid)
			if isinstance(answers[guid], Exception):
				raise answers[guid]
			return answers[guid]
		patcher = mock.patch('src.MediaPlayer.MediaServer')
		self.server = patcher.start()
		self.addCleanup(patcher.stop)
		self.server.return_value.read_playlist = read_playlist
		return self.connect()

	def load(self, player):
		"""Returns the song IDs of the playlists that could be read, by name"""
		return {playlist.name: [track.ID for track in playlist.tracks] for playlist in player.load_auto_playlists(player.read_playlists())}

	def test_reads_the_songs_from_the_media_server(self):
		player = self.connect_with_server({'a': [2, 1], 'b': []})
		self.assertEqual(self.load(player), {'a': [2, 1], 'b': []})
		self.server.assert_called_once_with(10500)

	def test_skips_a_playlist_that_can_not_be_read(self):
		player = self.connect_with_server({'a': MediaServerError('refused'), 'b': [1]})
		with self.assertLogs('PlexSync', 'WARNING') as logs:
			self.assertEqual(self.load(player), {'b': [1]})
		self.assertIn('a', logs.output[-1])

	def test_skips_a_playlist_with_a_song_that_is_not_in_the_database(self):
		player = self.connect_with_server({'a': [1, 99]})
		with self.assertLogs('PlexSync', 'WARNING'):
			self.assertEqual(self.load(player), {})

	def test_skips_a_playlist_without_a_guid(self):
		player = self.connect_with_server({'a': [1], 'b': [2]})
		playlists = player.read_playlists()
		playlists[0].guid = None
		with self.assertLogs('PlexSync', 'WARNING'):
			self.assertEqual([p.name for p in player.load_auto_playlists(playlists)], ['b'])
		self.assertEqual(self.asked, ['b'])

	def test_recognizes_random_order_in_databases_of_version_4(self):
		create_database(self.mm4)
		conn = REAL_CONNECT(self.mm4)
		conn.executescript("""
			ALTER TABLE Playlists ADD COLUMN QueryData TEXT;
			UPDATE Playlists SET ParentPlaylist = 0, IsAutoPlaylist = 1;
			UPDATE Playlists SET QueryData = '[AdvSO1]' || char(10) || 'Order=%RANDOM%' WHERE IDPlaylist = 1;
			UPDATE Playlists SET QueryData = '[AdvSO1]' || char(10) || 'Order=Songs.SongTitle' WHERE IDPlaylist = 2;
		""")
		conn.close()
		self.assertEqual({p.name for p in self.connect().read_playlists() if p.is_random}, {'rock', 'Live'})  # Live has no rules

	def test_stops_asking_when_mediamonkey_is_not_running(self):
		player = self.connect_with_server({'a': ConnectionRefusedError(), 'b': [1]})
		with self.assertLogs('PlexSync', 'WARNING') as logs:
			self.assertEqual(self.load(player), {})
		self.assertEqual(self.asked, ['a'])
		self.assertIn('running', logs.output[-1])

	def test_explains_that_sharing_is_switched_off(self):
		player = self.connect_with_server({'a': [1]}, enabled=0)
		with self.assertLogs('PlexSync', 'WARNING') as logs:
			self.assertEqual(self.load(player), {})
		self.assertIn('Media Sharing', logs.output[-1])

	def test_recognizes_playlists_in_random_order(self):
		player = self.connect_with_server({'sorted': [], 'random': [], 'partly': [], 'unsorted': []})
		orders = {'random': '[{"field":"random"}]', 'partly': '[{"field":"last played"},{"field":"random"}]'}
		conn = REAL_CONNECT(self.mm5)
		for guid, order in orders.items():
			conn.execute("UPDATE Playlists SET QueryDataJSON = ? WHERE GUID = ?", ('{"sortOrders":' + order + '}', guid))
		conn.execute("UPDATE Playlists SET QueryDataJSON = '{}' WHERE GUID = 'unsorted'")
		conn.commit()
		conn.close()
		self.assertEqual({p.name for p in player.read_playlists() if p.is_random}, {'random', 'partly'})


class ReadOnlyUriTest(unittest.TestCase):
	def test_database_on_a_network_share(self):
		self.assertEqual(read_only_uri('\\\\server\\my share\\MM.DB'), 'file:////server/my%20share/MM.DB?mode=ro')

	def test_local_database(self):
		self.assertEqual(read_only_uri('C:\\a#b\\MM.DB'), 'file:///C:/a%23b/MM.DB?mode=ro')


if __name__ == '__main__':
	unittest.main()
