import contextlib
import io
import logging
import os
import tempfile
import types
import unittest
from unittest import mock

from plexapi.exceptions import BadRequest

from src.default_ratings import DefaultRatings
from src.MediaPlayer import MediaMonkey
from src.sync_items import AudioTag, Playlist
from sync_ratings import PlexSync, parse_args


class SyncTest(unittest.TestCase):
	def create(self, sync, reverse=False, include_unrated=None):
		options = types.SimpleNamespace(
			reverse=reverse, player='MediaMonkey', dry=False, sync=sync, log='critical',
			server='server', username='user', passwd=None, token='token', db_path=None, include_unrated=include_unrated, skip_playlists=['Skipped'])
		with mock.patch.object(PlexSync, 'setup_logging'):
			agent = PlexSync(options)
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		agent.default_ratings.path = os.path.join(folder.name, 'default_ratings.json')
		agent.source_player.connect = agent.destination_player.connect = mock.Mock()
		return agent

	def test_warns_that_reverse_playlist_sync_is_not_supported(self):
		with self.assertLogs('PlexSync', 'WARNING') as logs:
			self.create(['playlists'], reverse=True).sync()
		self.assertIn('playlists', logs.output[0])

	def test_exits_with_an_error_when_ratings_could_not_be_written(self):
		agent = self.create(['tracks'], reverse=True)

		def fail():
			agent.destination_player.failed_updates = 2
		agent.sync_tracks = fail
		with self.assertLogs('PlexSync', 'ERROR') as logs, self.assertRaises(SystemExit) as exit_:
			agent.sync()
		self.assertEqual(exit_.exception.code, 1)
		self.assertIn('2 ratings', logs.output[-1])

	def test_ends_normally_when_everything_was_written(self):
		agent = self.create(['tracks'])
		agent.sync_tracks = mock.Mock()
		agent.sync()
		agent.sync_tracks.assert_called_once_with()

	def create_with_one_track(self, sync):
		"""Both players know the same file, but only the file identifies the track"""
		agent = self.create(sync)
		source = AudioTag(title='Song', file_path='C:\\m\\a.mp3')
		source.file_size, source.rating, source.track = 10, 0.6, 0
		part = types.SimpleNamespace(file='/m/a.mp3', size=10)
		self.plex_track = types.SimpleNamespace(
			title='Song', grandparentTitle='Artist', parentTitle='Album', userRating=None,
			media=[types.SimpleNamespace(parts=[part])], edit=mock.Mock())
		playlist = Playlist('List')
		playlist.tracks.append(source)
		agent.source_player.search_tracks = lambda key, value: [source]
		agent.source_player.read_playlists = lambda: [playlist]
		agent.destination_player.read_all_tracks = mock.Mock(return_value=[self.plex_track])
		agent.destination_player.find_playlist = lambda title: None
		agent.destination_player.create_playlist = mock.Mock(return_value=None)
		return agent

	def test_rates_the_track_with_the_same_file(self):
		self.create_with_one_track(['tracks']).sync()
		self.plex_track.edit.assert_called_once_with(**{'userRating.value': 6})

	def test_playlists_use_files_and_the_library_is_read_once(self):
		agent = self.create_with_one_track(['tracks', 'playlists'])
		agent.sync()
		agent.destination_player.create_playlist.assert_called_once_with('List', [self.plex_track])
		agent.destination_player.read_all_tracks.assert_called_once_with()


	def sync_playlists_with_failure(self, **failing):
		"""
		Syncs the playlists A and B, while the given methods of the Plex player fail as specified.
		:return: the last logged error
		"""
		agent = self.create_with_one_track(['playlists'])
		song = agent.source_player.read_playlists()[0].tracks[0]
		playlists = [Playlist('A'), Playlist('B')]
		for playlist in playlists:
			playlist.tracks.append(song)
		agent.source_player.read_playlists = lambda: playlists
		for name, effect in failing.items():
			setattr(agent.destination_player, name, mock.Mock(side_effect=effect))
		self.player = agent.destination_player
		with self.assertLogs('PlexSync', 'ERROR') as logs, self.assertRaises(SystemExit) as exit_:
			agent.sync()
		self.assertEqual(exit_.exception.code, 1)
		return logs.output[-1]

	def test_continues_with_the_next_playlist_when_one_is_refused(self):
		self.assertIn('1 playlists', self.sync_playlists_with_failure(create_playlist=[BadRequest('refused'), None]))
		self.assertEqual([call.args[0] for call in self.player.create_playlist.call_args_list], ['A', 'B'])

	def test_does_not_create_a_playlist_that_could_not_be_looked_up(self):
		self.assertIn('1 playlists', self.sync_playlists_with_failure(find_playlist=[BadRequest('refused'), None]))
		self.assertEqual([call.args[0] for call in self.player.create_playlist.call_args_list], ['B'])

	def test_skips_the_remaining_playlists_when_the_connection_fails(self):
		self.assertIn('2 playlists', self.sync_playlists_with_failure(create_playlist=ConnectionError('timeout')))
		self.assertEqual(self.player.create_playlist.call_count, 1)

	def sync_existing_playlists(self, *playlists, auto=()):
		"""
		Syncs (name, songs) while Plex has a playlist for each name. The song x is not in Plex.
		:return: the (name, songs) that were written
		"""
		agent = self.create(['playlists'])
		local = []
		for name, songs in playlists:
			local.append(Playlist(name))
			local[-1].tracks = [AudioTag(title=song) for song in songs]
			local[-1].is_auto_playlist = name in auto
		written = []
		agent.source_player.read_playlists = lambda: local
		agent.destination_player.read_all_tracks = lambda: []
		agent.destination_player.find_playlist = lambda title: title
		agent.destination_player.update_playlist = lambda playlist, tracks, keep_order: written.append((playlist, ''.join(tracks))) or True

		def match(pair):
			pair.destination = None if pair.source.title == 'x' else pair.source.title
		with mock.patch('src.sync_pair.TrackPair.match', match), self.assertLogs('PlexSync', 'INFO') as logs:
			agent.sync()
		self.logs = logs.output
		self.warnings = [line for line in logs.output if line.startswith('WARNING')]
		return written

	def test_does_not_overwrite_an_automatic_playlist_that_could_not_be_read(self):
		with mock.patch.object(MediaMonkey, 'load_auto_playlists', return_value=[]):
			self.assertEqual(self.sync_existing_playlists(('Chill', 'a'), ('chill', 'b'), ('Other', 'c'), auto=['Chill']), [('Other', 'c')])
		self.assertIn('same name', self.warnings[0])

	def test_an_existing_playlist_gets_all_songs_in_order(self):
		self.assertEqual(self.sync_existing_playlists(('A', 'cab')), [('A', 'cab')])
		self.assertEqual(self.warnings, [])

	def test_warns_about_songs_that_are_not_in_plex(self):
		self.assertEqual(self.sync_existing_playlists(('A', 'axb')), [('A', 'ab')])
		self.assertIn('1 of 3', self.warnings[0])

	def test_does_not_clear_a_playlist_without_any_song_to_put_in(self):
		self.assertEqual(self.sync_existing_playlists(('A', ''), ('B', 'x')), [])
		self.assertEqual(len([line for line in self.warnings if 'unchanged' in line]), 2)

	def test_playlists_with_the_same_name_do_not_overwrite_each_other(self):
		# Plex ignores the case when looking for a title
		self.assertEqual(self.sync_existing_playlists(('A', ''), ('A', 'ab'), ('a', 'c')), [('A', 'ab')])
		self.assertIn('same name', self.warnings[0])

	def test_skipped_playlists_are_not_synchronized(self):
		self.assertEqual(self.sync_existing_playlists(('skipped', 'a'), ('B', 'b')), [('B', 'b')])
		self.assertTrue(any('skipped' in line for line in self.logs))

	def test_a_new_playlist_is_completed_after_creating_it(self):
		agent = self.create_with_one_track(['playlists'])
		agent.destination_player.create_playlist.return_value = 'new'
		agent.destination_player.update_playlist = mock.Mock(return_value=True)
		agent.sync()
		agent.destination_player.update_playlist.assert_called_once_with('new', [self.plex_track], keep_order=True)

	def test_synchronizes_automatic_playlists_that_could_be_read(self):
		agent = self.create(['playlists'])
		playlists = [Playlist(name) for name in ('Skipped', 'Unreadable', 'Random', 'Sorted')]
		for playlist in playlists:
			playlist.is_auto_playlist = True
		playlists[2].is_random = True
		song = AudioTag(title='Song')
		song.ID = 1
		asked = []

		def load(auto_playlists):
			asked.extend(playlist.name for playlist in auto_playlists)
			for playlist in playlists[2:]:
				playlist.tracks = [song]
			return playlists[2:]
		agent.source_player.read_playlists = lambda: playlists
		agent.source_player.load_auto_playlists = load
		agent.destination_player.read_all_tracks = lambda: []
		agent.destination_player.find_playlist = lambda title: title
		agent.destination_player.update_playlist = mock.Mock(return_value=True)
		matched = []

		def match(pair):
			matched.append(pair.source)
			pair.destination = 'remote'
		with mock.patch('src.sync_pair.TrackPair.match', match):
			agent.sync()
		self.assertEqual(asked, ['Unreadable', 'Random', 'Sorted'])
		self.assertEqual(agent.destination_player.update_playlist.call_args_list, [
			mock.call('Random', ['remote'], keep_order=False), mock.call('Sorted', ['remote'], keep_order=True)])
		self.assertEqual(matched, [song])  # looked up once, although it is in both playlists

	def test_counts_a_playlist_that_is_not_identical_afterwards(self):
		agent = self.create_with_one_track(['playlists'])
		agent.destination_player.find_playlist = lambda title: title
		agent.destination_player.update_playlist = lambda playlist, tracks, keep_order: False
		with self.assertLogs('PlexSync', 'ERROR') as logs, self.assertRaises(SystemExit):
			agent.sync()
		self.assertIn('1 playlists', logs.output[-1])

	def create_with_tracks(self, *ratings, **options):
		"""
		Both players have the files 0.mp3, 1.mp3, ... for each (MediaMonkey rating, Plex rating).
		self.edits lists the (track number, rating) written to Plex, in order.
		"""
		agent = self.create(['tracks'], **options)
		self.edits, sources, destinations = [], [], []
		for number, (source_rating, plex_rating) in enumerate(ratings):
			source = AudioTag(title='Song', file_path='C:\\m\\{}.mp3'.format(number))
			source.file_size, source.rating, source.track = 10, source_rating, 0
			sources.append(source)
			part = types.SimpleNamespace(file='/m/{}.mp3'.format(number), size=10)
			destinations.append(types.SimpleNamespace(
				title='Song', grandparentTitle='Artist', parentTitle='Album', userRating=plex_rating, key=str(number), guid='local://{}'.format(number),
				media=[types.SimpleNamespace(parts=[part])],
				edit=lambda number=number, **values: self.edits.append((number, values['userRating.value']))))
		agent.source_player.search_tracks = lambda key, value: [s for s in sources if s.rating > 0] if key == 'rating' else []
		agent.source_player.read_unrated_tracks = lambda: [s for s in sources if s.rating <= 0]
		agent.destination_player.read_all_tracks = lambda: destinations
		self.sources, self.destinations = sources, destinations
		agent.destination_player.search_tracks = lambda key, value: []
		return agent

	def test_ignores_unrated_tracks_by_default(self):
		self.create_with_tracks((0, None), (0.6, None)).sync()
		self.assertEqual(self.edits, [(1, 6)])

	def test_rates_tracks_that_are_unrated_on_both_sides(self):
		self.create_with_tracks((0, None), (0, 0.0), include_unrated=0.5).sync()
		self.assertEqual(self.edits, [(0, 1), (1, 1)])

	def test_uses_the_chosen_rating_for_unrated_tracks(self):
		self.create_with_tracks((0, None), include_unrated=2.5).sync()
		self.assertEqual(self.edits, [(0, 5)])

	def test_keeps_a_plex_rating_when_the_local_track_is_unrated(self):
		self.create_with_tracks((0, 8.0), include_unrated=0.5).sync()
		self.assertEqual(self.edits, [])

	def test_writes_real_ratings_last(self):
		# Plex shares one rating between copies of a recording, so the last one written counts
		self.create_with_tracks((0.6, None), (0, None), include_unrated=0.5).sync()
		self.assertEqual(self.edits, [(1, 1), (0, 6)])

	def test_rates_a_track_once_if_several_unrated_copies_match_it(self):
		agent = self.create_with_tracks((0, None), (0, None), include_unrated=0.5)
		self.sources[1].file_path = self.sources[0].file_path
		agent.sync()
		self.assertEqual(self.edits, [(0, 1)])

	def sync_with_failure(self, error):
		"""The first unrated track can not be written"""
		agent = self.create_with_tracks((0, None), (0, None), (0.6, None), include_unrated=0.5)
		self.destinations[0].edit = mock.Mock(side_effect=error)
		with self.assertLogs('PlexSync', 'ERROR') as logs, self.assertRaises(SystemExit) as exit_:
			agent.sync()
		self.assertEqual(exit_.exception.code, 1)
		return logs.output[-1]

	def test_continues_when_an_unrated_track_is_refused(self):
		self.assertIn('1 ratings', self.sync_with_failure(BadRequest('refused')))
		self.assertEqual(self.edits, [(1, 1), (2, 6)])

	def test_skips_unrated_tracks_but_not_real_ratings_when_the_connection_fails(self):
		self.assertIn('2 ratings', self.sync_with_failure(ConnectionError('timeout')))
		self.assertEqual(self.edits, [(2, 6)])

	def test_dry_run_does_not_rate_unrated_tracks(self):
		agent = self.create_with_tracks((0, None), include_unrated=0.5)
		agent.options.dry = agent.destination_player.dry_run = True
		agent.sync()
		self.assertEqual(self.edits, [])
		self.assertFalse(agent.default_ratings.includes('0', 0.1))

	def sync_ratings_with_failure(self, error, *ratings, answers=()):
		"""The first track can not be written"""
		agent = self.create_with_tracks(*ratings)
		self.destinations[0].edit = mock.Mock(side_effect=error)
		with self.assertLogs('PlexSync', 'ERROR') as logs, self.assertRaises(SystemExit) as exit_, \
				mock.patch('builtins.input', side_effect=list(answers)), contextlib.redirect_stdout(io.StringIO()):
			agent.sync()
		self.assertEqual(exit_.exception.code, 1)
		return logs.output[-1]

	def test_continues_when_a_rating_is_refused(self):
		self.assertIn('1 ratings', self.sync_ratings_with_failure(BadRequest('refused'), (0.4, None), (0.6, None)))
		self.assertEqual(self.edits, [(1, 6)])

	def test_skips_the_remaining_ratings_when_the_connection_fails(self):
		self.assertIn('2 ratings', self.sync_ratings_with_failure(ConnectionError('timeout'), (0.4, None), (0.6, None)))
		self.assertEqual(self.edits, [])

	def test_continues_when_the_rating_of_a_conflict_is_refused(self):
		self.assertIn('1 ratings', self.sync_ratings_with_failure(BadRequest('refused'), (0.4, 2.0), (0.6, 2.0), answers=['1']))
		self.assertEqual(self.edits, [(1, 6)])

	def test_continues_when_the_rating_of_a_single_conflict_is_refused(self):
		self.assertIn('1 ratings', self.sync_ratings_with_failure(BadRequest('refused'), (0.4, 2.0), (0.6, 2.0), answers=['3', '1', '1']))
		self.assertEqual(self.edits, [(1, 6)])

	def reverse_sync(self, defaults, *ratings):
		"""Syncs tracks with the Plex keys 0, 1, ... and these ratings. Returns the titles of the tracks it tried to match."""
		agent = self.create(['tracks'], reverse=True)
		agent.default_ratings.add(defaults)
		tracks = []
		for number, rating in enumerate(ratings):
			track = AudioTag(title='Song {}'.format(number))
			track.ID, track.rating = str(number), rating
			tracks.append(track)
		agent.source_player.search_tracks = lambda key, value: tracks
		agent.destination_player.read_all_tracks = lambda: []
		searched = []
		agent.destination_player.search_tracks = lambda key, value: searched.append(value) or []
		with self.assertLogs('PlexSync', 'INFO') as logs:
			agent.sync()
		self.logs = logs.output
		return searched

	def test_reverse_skips_ratings_that_were_only_defaults(self):
		self.assertEqual(self.reverse_sync({'0': 0.1}, 0.1, 0.1), ['Song 1'])
		self.assertTrue(any('Skipping 1 ' in line for line in self.logs))

	def test_reverse_copies_a_default_that_was_changed_in_plex(self):
		self.assertEqual(self.reverse_sync({'0': 0.1}, 0.8), ['Song 0'])

	def test_remembers_default_ratings_but_not_real_ones(self):
		agent = self.create_with_tracks((0, None), (0.1, None), include_unrated=0.5)
		agent.sync()
		saved = DefaultRatings(agent.default_ratings.path, 'server')
		self.assertEqual([saved.includes(key, 0.1) for key in '01'], [True, False])

	def test_remembers_default_ratings_before_writing_them(self):
		# Otherwise an interruption leaves ratings in Plex that look like real ones
		agent = self.create_with_tracks((0, None), include_unrated=0.5)
		remembered = []
		self.destinations[0].edit = lambda **values: remembered.append(
			DefaultRatings(agent.default_ratings.path, 'server').includes('0', 0.1))
		agent.sync()
		self.assertEqual(remembered, [True])

	def test_writes_nothing_if_default_ratings_can_not_be_remembered(self):
		agent = self.create_with_tracks((0, None), include_unrated=0.5)
		with open(agent.default_ratings.path, 'w') as file:
			file.write('damaged')
		with self.assertRaises(ValueError):
			agent.sync()
		self.assertEqual(self.edits, [])

	def test_remembers_copies_that_share_the_default_rating(self):
		agent = self.create_with_tracks((0, None), (0, None), include_unrated=0.5)
		self.destinations[0].guid = self.destinations[1].guid = 'plex://track/1'
		agent.source_player.read_unrated_tracks = lambda: self.sources[:1]
		agent.sync()
		self.assertTrue(agent.default_ratings.includes('1', 0.1))

	def test_server_name_is_not_case_sensitive(self):
		agent = self.create(['tracks'])
		agent.default_ratings.add({'0': 0.1})
		self.assertTrue(DefaultRatings(agent.default_ratings.path, 'Server').includes('0', 0.1))

	def test_a_track_that_needs_no_rating_does_not_stop_the_others(self):
		agent = self.create_with_tracks((0.4, None), (0.6, None))
		with mock.patch('sync_ratings.TrackPair.sync', side_effect=[False, True]) as sync:
			agent.sync()
		self.assertEqual(sync.call_count, 2)

	def test_counts_a_new_rating_that_is_refused(self):
		self.assertIn('1 ratings', self.sync_ratings_with_failure(BadRequest('refused'), (0.4, 2.0), answers=['3', '3', '8', '4']))

	def test_asks_again_after_an_invalid_new_rating(self):
		agent = self.create_with_tracks((0.4, 2.0))
		agent.source_player.update_rating = mock.Mock()
		with mock.patch('builtins.input', side_effect=['3', '3', '11', '3', 'x', '3', '8']), contextlib.redirect_stdout(io.StringIO()):
			agent.sync()
		self.assertEqual(self.edits, [(0, 8)])

	def test_default_ratings_belong_to_one_server(self):
		agent = self.create(['tracks'])
		agent.default_ratings.add({'0': 0.1})
		other = DefaultRatings(agent.default_ratings.path, 'other')
		self.assertFalse(other.includes('0', 0.1))
		other.add({'1': 0.1})
		self.assertTrue(DefaultRatings(agent.default_ratings.path, 'server').includes('0', 0.1))

	def test_warns_that_unrated_tracks_are_ignored_in_reverse(self):
		agent = self.create(['tracks'], reverse=True, include_unrated=0.5)
		agent.source_player.search_tracks = lambda key, value: []
		agent.destination_player.read_all_tracks = lambda: []
		with self.assertLogs('PlexSync', 'WARNING') as logs:
			agent.sync()
		self.assertIn('unrated', logs.output[0])


class OutputTest(unittest.TestCase):
	def test_characters_that_the_output_does_not_support_are_replaced(self):
		"""Output that is redirected to a file uses the code page of Windows, which lacks most characters"""
		logger = logging.getLogger('PlexSync')
		self.addCleanup(setattr, logger, 'handlers', logger.handlers[:])
		self.addCleanup(logger.setLevel, logger.level)
		written = io.BytesIO()
		output = io.TextIOWrapper(written, encoding='cp1252')
		errors = io.StringIO()
		options = types.SimpleNamespace(reverse=False, player='MediaMonkey', dry=True, log='info', server='server')
		with mock.patch('logging.FileHandler', lambda **_: logging.NullHandler()), \
				mock.patch('sys.stdout', output), mock.patch('sys.stderr', errors):
			agent = PlexSync(options)
			agent.logger.info('A\u2010B')
			print('C\u2010D')
			output.flush()
		self.assertEqual(errors.getvalue(), '')
		self.assertIn(b'A\\u2010B', written.getvalue())
		self.assertIn(b'C\\u2010D', written.getvalue())


class ParseArgsTest(unittest.TestCase):
	def parse(self, *arguments, config=''):
		"""Parses in an empty folder, so that the config.ini of the user is not read"""
		previous = os.getcwd()
		with tempfile.TemporaryDirectory() as folder:
			os.chdir(folder)
			try:
				with open('config.ini', 'w') as file:
					file.write(config)
				with mock.patch('sys.argv', ['sync_ratings.py', '--server', 's', '--username', 'u', *arguments]):
					return parse_args()
			finally:
				os.chdir(previous)

	def test_unrated_tracks_are_not_included_by_default(self):
		self.assertIsNone(self.parse().include_unrated)

	def test_unrated_tracks_get_half_a_star_unless_specified(self):
		self.assertEqual(self.parse('--include-unrated').include_unrated, 0.5)
		self.assertEqual(self.parse('--include-unrated', '2').include_unrated, 2)

	def test_reads_the_rating_for_unrated_tracks_from_the_config_file(self):
		self.assertEqual(self.parse(config='include_unrated = 1.5').include_unrated, 1.5)

	def test_template_line_works_when_uncommented(self):
		template = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.ini.template')
		with open(template) as file:
			line = next(line for line in file if line.startswith('#include_unrated'))
		self.assertEqual(self.parse(config=line[1:]).include_unrated, 0.5)

	def test_skipped_playlists_can_be_chosen(self):
		self.assertEqual(self.parse().skip_playlists, [
			'Favorites - 1 Audio CD Worth (74 min)', 'Favorites - 1 MP3 CD Worth (650 MB)', 'Accessible Tracks'])
		self.assertEqual(self.parse('--skip-playlists').skip_playlists, [])
		self.assertEqual(self.parse(config='skip_playlists = [My List (1 hr), Radio]').skip_playlists, ['My List (1 hr)', 'Radio'])

	def test_command_line_overrides_the_config_file(self):
		self.assertEqual(self.parse('--include-unrated', '2', config='include_unrated = 1.5').include_unrated, 2)

	def test_rejects_ratings_that_are_not_half_stars_up_to_5(self):
		for value in ('0', '-1', '0.3', '5.5', 'nan', 'many'):
			with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()) as errors:
				with self.assertRaises(SystemExit):
					self.parse('--include-unrated=' + value)
				self.assertIn('0.5 to 5', errors.getvalue())


if __name__ == '__main__':
	unittest.main()
