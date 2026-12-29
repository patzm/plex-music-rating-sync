import types
import unittest
from unittest import mock

from plexapi.exceptions import BadRequest, Unauthorized

from src.MediaPlayer import PlexPlayer


class PartialTrack:
	"""Like plexapi, sends a request when an attribute without a value is read"""
	def __init__(self, **attributes):
		self.__dict__.update(attributes)

	def __getattribute__(self, name):
		value = object.__getattribute__(self, name)
		if value is None:
			raise AssertionError('reading {} sends a request'.format(name))
		return value


class ConnectTest(unittest.TestCase):
	def connect(self, prompted=(), **credentials):
		"""Signs in while plex.tv rejects everything. Returns the credentials that were tried."""
		tried = []

		def reject(username, password=None, token=None):
			tried.append(password or token)
			raise Unauthorized('(401) unauthorized')

		with mock.patch('src.MediaPlayer.MyPlexAccount', reject), \
				mock.patch('src.MediaPlayer.time.sleep'), \
				mock.patch('src.MediaPlayer.getpass.getpass', side_effect=list(prompted)), \
				self.assertRaises(SystemExit) as exit_:
			PlexPlayer().connect('server', 'user', **credentials)
		self.assertEqual(exit_.exception.code, 1)
		return tried

	def test_asks_again_after_a_wrong_password(self):
		self.assertEqual(self.connect(prompted=['a', 'b', 'c']), ['a', 'b', 'c'])

	def test_asks_after_a_wrong_password_option(self):
		self.assertEqual(self.connect(prompted=['b', 'c'], password='a'), ['a', 'b', 'c'])

	def test_does_not_retry_a_rejected_token(self):
		self.assertEqual(self.connect(token='t'), ['t'])


class FakePlaylist:
	"""Like a playlist of plexapi: changes are only visible after reload(), and Plex ignores a song that is in the playlist already"""
	key = '/playlists/1'
	title = 'List'

	def __init__(self, songs, smart=False, playlist_type='audio', refused=''):
		self.smart, self.playlistType, self.refused = smart, playlist_type, refused
		self.requests = []
		self.next_id = 1
		self.entries = []
		self._server = types.SimpleNamespace(query=self.query, _session=types.SimpleNamespace(delete='delete', put='put'))
		for song in songs:
			self.append(song)
		self.reload()

	def append(self, song):
		if any(entry.key == song for entry in self.entries):
			return
		self.entries.append(types.SimpleNamespace(key=song, title=song, playlistItemID=self.next_id))
		self.next_id += 1

	def items(self):
		return self.visible

	def reload(self):
		self.visible = list(self.entries)

	def addItems(self, tracks):
		if any(track.key in self.refused for track in tracks):
			raise BadRequest('refused')
		self.requests.append('add ' + ''.join(track.key for track in tracks))
		for track in tracks:
			self.append(track.key)

	def query(self, path, method):
		url, _, after = path.partition('?after=')
		parts = url.removeprefix(self.key + '/items/').split('/')
		entry = next(e for e in self.entries if e.playlistItemID == int(parts[0]))
		self.requests.append(('move ' if parts[1:] else 'remove ') + entry.key)
		assert (method, parts[1:]) in (('delete', []), ('put', ['move']))
		self.entries.remove(entry)
		if parts[1:]:
			position = next(i for i, e in enumerate(self.entries) if e.playlistItemID == int(after)) + 1 if after else 0
			self.entries.insert(position, entry)


class UpdatePlaylistTest(unittest.TestCase):
	def update(self, before, wanted, dry_run=False, keep_order=True, **options):
		self.playlist = FakePlaylist(before, **options)
		player = PlexPlayer()
		player.dry_run = dry_run
		tracks = [types.SimpleNamespace(key=key, title=key, grandparentTitle='Artist', parentTitle='Album') for key in wanted]
		self.result = player.update_playlist(self.playlist, tracks, keep_order=keep_order)
		return ''.join(entry.key for entry in self.playlist.entries)

	def test_makes_the_playlist_identical(self):
		for before, wanted in (
				('abc', 'abcd'), ('abc', 'ac'), ('abc', 'cba'), ('abc', 'xaybz'), ('abc', 'xyz'),
				('ab', 'ca'), ('', 'ab')):
			with self.subTest(before=before, wanted=wanted):
				self.assertEqual(self.update(before, wanted), wanted)
				self.assertTrue(self.result)

	def test_a_repeated_song_is_only_wanted_once(self):
		for keep_order in (True, False):
			with self.subTest(keep_order=keep_order):
				self.assertEqual(self.update('b', 'babcb', keep_order=keep_order), 'bac')
				self.assertTrue(self.result)

	def test_does_not_touch_an_identical_playlist(self):
		self.update('abc', 'abc')
		self.assertEqual(self.playlist.requests, [])

	def test_moves_only_the_song_that_changed_its_place(self):
		self.assertEqual(self.update('abcdef', 'bcdefa'), 'bcdefa')
		self.assertEqual(self.playlist.requests, ['move a'])

	def test_adds_before_removing_so_that_the_playlist_is_never_empty(self):
		self.update('a', 'b')
		self.assertEqual(self.playlist.requests, ['add b', 'remove a'])

	def test_a_refused_song_does_not_prevent_the_other_changes(self):
		with self.assertLogs('PlexSync', 'ERROR'):
			self.assertEqual(self.update('ab', 'cxb', refused='x'), 'cb')
		self.assertFalse(self.result)

	def test_removes_nothing_if_no_wanted_song_could_be_added(self):
		with self.assertLogs('PlexSync', 'ERROR'):
			self.assertEqual(self.update('ab', 'x', refused='x'), 'ab')
		self.assertFalse(self.result)

	def test_reports_when_the_playlist_is_still_different(self):
		with mock.patch.object(FakePlaylist, 'query'), self.assertLogs('PlexSync', 'ERROR'):
			self.update('ab', 'ba')
		self.assertFalse(self.result)

	def test_without_an_order_only_the_songs_are_made_identical(self):
		self.assertEqual(self.update('abc', 'dcab', keep_order=False), 'abcd')
		self.assertTrue(self.result)
		self.assertEqual(self.update('abc', 'cb', keep_order=False), 'bc')
		self.assertEqual(self.update('abc', 'cba', keep_order=False), 'abc')
		self.assertEqual(self.playlist.requests, [])

	def test_adds_many_songs_in_parts(self):
		# Plex gets the tracks in the URL, whose length is limited
		with mock.patch.object(PlexPlayer, 'playlist_batch_size', 2):
			self.assertEqual(self.update('', 'abcde'), 'abcde')
		self.assertEqual(self.playlist.requests, ['add ab', 'add cd', 'add e'])

	def test_creates_a_long_playlist_with_the_first_part(self):
		player = PlexPlayer()
		player.plex_api_connection = mock.Mock()
		with mock.patch.object(PlexPlayer, 'playlist_batch_size', 2):
			player.create_playlist('List', ['a', 'b', 'c'])
		player.plex_api_connection.createPlaylist.assert_called_once_with(title='List', items=['a', 'b'])

	def test_dry_run_changes_nothing(self):
		self.assertEqual(self.update('abc', 'xcb', dry_run=True), 'abc')
		self.assertEqual(self.playlist.requests, [])

	def test_refuses_playlists_that_are_not_plain_music_playlists(self):
		for options in ({'smart': True}, {'playlist_type': 'video'}):
			with self.subTest(**options), self.assertRaises(BadRequest):
				self.update('ab', 'a', **options)


class TrackFilesTest(unittest.TestCase):
	def test_lists_every_file_of_a_track(self):
		def media(*files):
			return types.SimpleNamespace(parts=[types.SimpleNamespace(file=file, size=size) for file, size in files])
		track = types.SimpleNamespace(media=[media(('/m/a.mp3', 1)), media(('/m/a.flac', 2))])
		self.assertEqual(PlexPlayer().track_files(track), [('/m/a.mp3', 1), ('/m/a.flac', 2)])

	def test_metadata_includes_the_file(self):
		part = types.SimpleNamespace(file='/m/a.mp3', size=7)
		track = types.SimpleNamespace(
			title='Song', grandparentTitle='Artist', parentTitle='Album', index=1, userRating=6.0, key='/library/1',
			locations=['/m/a.mp3'], media=[types.SimpleNamespace(parts=[part])])
		tag = PlexPlayer().read_track_metadata(track)
		self.assertEqual((tag.file_path, tag.file_size), ('/m/a.mp3', 7))

	def test_metadata_of_an_untagged_track_is_empty_text(self):
		track = types.SimpleNamespace(
			title=None, grandparentTitle=None, parentTitle=None, index=None, userRating=6.0, key='/library/1', locations=[None], media=[])
		tag = PlexPlayer().read_track_metadata(track)
		self.assertEqual(str(tag), ' -  - ')
		self.assertIsNone(tag.file_path)

	def test_metadata_includes_every_file(self):
		parts = [types.SimpleNamespace(file='/m/a.flac', size=1), types.SimpleNamespace(file='/m/a.mp3', size=2)]
		track = types.SimpleNamespace(
			title='Song', grandparentTitle='Artist', parentTitle='Album', index=1, userRating=6.0, key='/library/1',
			media=[types.SimpleNamespace(parts=parts)])
		self.assertEqual(PlexPlayer().read_track_metadata(track).files, [('/m/a.flac', 1), ('/m/a.mp3', 2)])


class RequestsTest(unittest.TestCase):
	def test_formatting_an_untagged_track_sends_no_request(self):
		self.assertEqual(PlexPlayer.format(PartialTrack(title='Song', grandparentTitle='Artist', parentTitle=None)), 'Artist -  - Song')

	def test_remembers_the_written_rating(self):
		track = types.SimpleNamespace(title='Song', grandparentTitle='A', parentTitle='B', userRating=4.0, edit=mock.Mock())
		PlexPlayer().update_rating(track, 0.8)
		self.assertEqual(track.userRating, 8)


if __name__ == '__main__':
	unittest.main()
