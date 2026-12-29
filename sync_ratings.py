#!/usr/bin/env python3
from typing import Optional

import argparse
import configargparse
import locale
import logging
import sys

from plexapi.exceptions import PlexApiException

from src.default_ratings import DefaultRatings
from src.file_index import FileIndex
from src.sync_pair import TrackPair, SyncState, PlaylistPair
from src.MediaPlayer import MediaMonkey, MediaPlayer, PlexPlayer


class InfoFilter(logging.Filter):
	def filter(self, rec):
		return rec.levelno in (logging.DEBUG, logging.INFO)


# Playlists that MediaMonkey creates itself: random selections that are different each time, and the whole library
DEFAULT_SKIP_PLAYLISTS = [
	'Favorites - 1 Audio CD Worth (74 min)', 'Favorites - 1 MP3 CD Worth (650 MB)', 'Accessible Tracks']


class PlexSync:
	log_levels = {
		'CRITICAL': logging.CRITICAL,
		'ERROR': logging.ERROR,
		'WARNING': logging.WARNING,
		'INFO': logging.INFO,
		'DEBUG': logging.DEBUG
	}

	def __init__(self, options):
		self.logger = logging.getLogger('PlexSync')
		self.options = options
		self.setup_logging()
		self.source_player: Optional[MediaPlayer] = None
		self.destination_player: Optional[MediaPlayer] = None
		if self.options.reverse:
			self.source_player = PlexPlayer()
			self.destination_player = self.get_player()
		else:
			self.source_player = self.get_player()
			self.destination_player = PlexPlayer()
		self.source_player.dry_run = self.destination_player.dry_run = self.options.dry
		self._file_index = None
		self.failed_playlists = 0  # number of playlists that could not be synchronized completely
		self.default_ratings = DefaultRatings('default_ratings.json', self.options.server)

	def get_player(self):
		"""
		:rtype: MediaPlayer
		"""
		_player = self.options.player.lower()
		supported_players = {MediaMonkey.name()}
		if _player == MediaMonkey.name().lower():
			return MediaMonkey()
		else:
			self.logger.error('Valid players: {}'.format(', '.join(supported_players)))
			self.logger.error('Unsupported player selected: {}'.format(self.options.player))
			exit(1)

	def setup_logging(self):
		self.logger.setLevel(logging.DEBUG)

		# Set up the two formatters
		formatter_brief = logging.Formatter(fmt='[%(asctime)s] %(levelname)s: %(message)s', datefmt='%H:%M:%S')
		formatter_explicit = logging.Formatter(
			fmt='[%(asctime)s] %(levelname)s [%(name)s.%(funcName)s:%(lineno)d] %(message)s',
			datefmt='%H:%M:%S'
		)

		# Set up the file logger
		fh = logging.FileHandler(filename='sync_ratings.log', encoding='utf-8', mode='w')
		fh.setLevel(logging.DEBUG)
		fh.setFormatter(formatter_explicit)
		self.logger.addHandler(fh)

		# Set up the error / warning command line logger
		ch_err = logging.StreamHandler(stream=sys.stderr)
		ch_err.setFormatter(formatter_explicit)
		ch_err.setLevel(logging.WARNING)
		self.logger.addHandler(ch_err)

		# Names of tracks can contain characters that the output does not support, for example if it is redirected to a file
		if hasattr(sys.stdout, 'reconfigure'):
			sys.stdout.reconfigure(errors='backslashreplace')

		# Set up the verbose info / debug command line logger
		ch_std = logging.StreamHandler(stream=sys.stdout)
		ch_std.setFormatter(formatter_brief)
		ch_std.addFilter(InfoFilter())
		level = -1
		if isinstance(self.options.log, str):
			try:
				level = self.log_levels[self.options.log.upper()]
			except KeyError:
				pass
		elif isinstance(self.options.log, int):
			if 0 <= self.options.log <= 50:
				level = self.options.log

		if level < 0:
			print('Valid logging levels specified by either key or value:{}'.format('\n\t'.join(
				'{}: {}'.format(key, value) for key, value in self.log_levels.items()))
			)
			raise RuntimeError('Invalid logging level selected: {}'.format(level))
		else:
			ch_std.setLevel(level)
			self.logger.addHandler(ch_std)

	def sync(self):
		if self.options.reverse:
			self.source_player.connect(
				server=self.options.server,
				username=self.options.username,
				password=self.options.passwd,
				token=self.options.token
			)
			self.destination_player.connect(db_path=getattr(self.options, 'db_path', None))
		else:
			self.destination_player.connect(
				server=self.options.server,
				username=self.options.username,
				password=self.options.passwd,
				token=self.options.token
			)
			self.source_player.connect(db_path=getattr(self.options, 'db_path', None))

		for sync_item in self.options.sync:
			if sync_item.lower() == "tracks":
				self.logger.info('Starting to sync track ratings from {} to {}'.format(self.source_player.name(), self.destination_player.name()))
				self.sync_tracks()
			elif sync_item.lower() == "playlists":
				# TODO: finish implementing playlist sync for MediaMonkey -> Plex
				if self.options.reverse:
					self.logger.warning('Skipping playlists: syncing playlists from {} to {} is not supported'.format(
						self.source_player.name(), self.destination_player.name()))
				else:
					self.logger.info('Starting to sync playlists from {} to {}'.format(self.source_player.name(), self.destination_player.name()))
					self.sync_playlists()
			else:
				raise ValueError('Invalid sync item selected: {}'.format(sync_item))

		failed_updates = self.source_player.failed_updates + self.destination_player.failed_updates
		if failed_updates > 0:
			self.logger.error('{} ratings could not be written, see the errors above'.format(failed_updates))
		if self.failed_playlists > 0:
			self.logger.error('{} playlists could not be synchronized completely, see the errors above'.format(self.failed_playlists))
		if failed_updates > 0 or self.failed_playlists > 0:
			sys.exit(1)

	@property
	def file_index(self):
		"""Index of the files in the destination player's library, read on first use"""
		if self._file_index is None:
			self.logger.info('Reading the files of all tracks from {}'.format(self.destination_player.name()))
			tracks = self.destination_player.read_all_tracks()
			self._file_index = FileIndex((track, self.destination_player.track_files(track)) for track in tracks)
		return self._file_index

	def match_unrated_tracks(self):
		"""
		:return: pairs of tracks that have no rating in either player, if they should be included
		"""
		if self.options.include_unrated is None:
			return []
		if self.options.reverse:
			self.logger.warning('Ignoring unrated tracks: including them is only supported when syncing to Plex')
			return []
		tracks = self.source_player.read_unrated_tracks()
		self.logger.info('Attempting to match {} unrated tracks'.format(len(tracks)))
		pairs = [TrackPair(self.source_player, self.destination_player, track, self.file_index) for track in tracks]
		matched = [pair for pair in pairs if pair.match()]
		# Several copies can match the same track
		unrated = {id(pair.destination): pair for pair in matched if pair.rating_destination <= 0}
		self.logger.info('Matched {}/{} unrated tracks to {} tracks that are unrated in {} as well'.format(
			len(matched), len(pairs), len(unrated), self.destination_player.name()))
		return list(unrated.values())

	def write_ratings(self, pairs, write):
		"""
		Writes the rating of each pair. Failures are only counted, so that they do not prevent others from being written.
		:param write: function that writes the rating of a pair
		"""
		for position, pair in enumerate(pairs):
			try:
				write(pair)
			except PlexApiException as e:
				self.logger.error('Failed to rate {}: {}'.format(pair.source, e))
				self.destination_player.failed_updates += 1
			except OSError as e:  # includes all connection errors; do not wait for a timeout for every track
				self.logger.error('Failed to rate {}, skipping the remaining tracks of this step: {}'.format(pair.source, e))
				self.destination_player.failed_updates += len(pairs) - position
				break

	def rate_unrated_tracks(self, pairs):
		self.logger.info('Rating {} unrated tracks with {} stars'.format(len(pairs), self.options.include_unrated))
		rating = self.options.include_unrated / 5
		if pairs and not self.options.dry:
			# Remember them first: if writing is interrupted, a rating that was not remembered would look like a real one.
			# Plex shares the rating between copies of a recording, which have the same guid.
			guids = {pair.destination.guid for pair in pairs}
			self.default_ratings.add({track.key: rating for track in self.file_index.tracks if track.guid in guids})
		self.write_ratings(pairs, lambda pair: self.destination_player.update_rating(pair.destination, rating))

	def without_default_ratings(self, tracks):
		"""Leaves out Plex tracks that were only rated because of --include-unrated"""
		chosen = [track for track in tracks if not self.default_ratings.includes(track.ID, track.rating)]
		if len(chosen) < len(tracks):
			self.logger.info('Skipping {} tracks that only have the default rating for unrated tracks'.format(len(tracks) - len(chosen)))
		return chosen

	def sync_tracks(self):
		tracks = self.source_player.search_tracks(key="rating", value=True)
		if self.options.reverse:
			tracks = self.without_default_ratings(tracks)
		self.logger.info('Attempting to match {} tracks'.format(len(tracks)))
		sync_pairs = [TrackPair(self.source_player, self.destination_player, track, self.file_index) for track in tracks]

		self.logger.info('Matching source tracks with destination player')
		matched = 0
		for pair in sync_pairs:
			if pair.match():
				matched += 1
		by_file = sum(pair.matched_by_file for pair in sync_pairs)
		self.logger.info('Matched {}/{} tracks, {} of them by file'.format(matched, len(sync_pairs), by_file))

		pairs_unrated = self.match_unrated_tracks()

		if self.options.dry:
			self.logger.info('Running a DRY RUN. No changes will be propagated!')
		if pairs_unrated:
			# Plex shares one rating between copies of a recording, so real ratings have to be written after these
			self.rate_unrated_tracks(pairs_unrated)
		pairs_need_update = [pair for pair in sync_pairs if pair.sync_state is SyncState.NEEDS_UPDATE]
		self.logger.info('Synchronizing {} matching tracks without conflicts'.format(len(pairs_need_update)))
		self.write_ratings(pairs_need_update, lambda pair: pair.sync())

		pairs_conflicting = [pair for pair in sync_pairs if pair.sync_state is SyncState.CONFLICTING]
		self.logger.info('{} pairs have conflicting ratings'.format(len(pairs_conflicting)))

		choose = True
		while choose:
			choose = False
			if len(pairs_conflicting) > 0:
				prompt = {
					"1": "Keep all ratings from {} and update {}".format(pair.source_player.name(), pair.destination_player.name()),
					"2": "Keep all ratings from {} and update {}".format(pair.destination_player.name(), pair.source_player.name()),
					"3": "Choose rating for each track",
					"4": "Display all conflicts",
					"5": "Don\'t resolve conflicts"
				}
				for key in prompt:
					print('\t[{}]: {}'.format(key, prompt[key]))
				choice = input('Select how to resolve conflicting rating: ')
				if choice == '1':
					# do what you were going to do anyway
					self.write_ratings(pairs_conflicting, lambda pair: pair.sync(force=True))
				elif choice == '2':
					for pair in pairs_conflicting:
						# reverse source and destination assignment
						(
							pair.source, pair.source_player, pair.rating_source,
							pair.destination, pair.destination_player, pair.rating_destination
						) = (
								pair.destination, pair.destination_player, pair.rating_destination,
								pair.source, pair.source_player, pair.rating_source
							)
					self.write_ratings(pairs_conflicting, lambda pair: pair.sync(force=True))
				elif choice == '3':
					canceled = False

					def resolve(pair):
						nonlocal canceled
						canceled = canceled or not pair.resolve_conflict()
					self.write_ratings(pairs_conflicting, resolve)
				elif choice == '4':
					for pair in pairs_conflicting:
						print('Conflict: {} (Source - {}: {} | Destination - {}: {})'.format(
							pair.source, pair.source_player.name(), pair.rating_source, pair.destination_player.name(), pair.rating_destination)
						)
					choose = True
				elif choice != '5':
					print('{} is not a valid choice, please try again.'.format(choice))
					choose = True

	def sync_playlists(self):
		if self.options.reverse:
			raise NotImplementedError
		playlists = self.source_player.read_playlists()
		skipped_names = {name.casefold() for name in self.options.skip_playlists}
		skipped = [playlist.name for playlist in playlists if playlist.name.casefold() in skipped_names]
		if skipped:
			self.logger.info('Skipping these playlists, see --skip-playlists: {}'.format(', '.join(skipped)))
		playlists = [playlist for playlist in playlists if playlist.name.casefold() not in skipped_names]
		auto_playlists = [playlist for playlist in playlists if playlist.is_auto_playlist]
		loaded = self.source_player.load_auto_playlists(auto_playlists) if auto_playlists else []
		playlists = [playlist for playlist in playlists if not playlist.is_auto_playlist or playlist in loaded]

		playlist_pairs, matches = [], {}
		# The names of automatic playlists that could not be read are taken as well, so that another one does not replace them
		names = {playlist.name.casefold() for playlist in auto_playlists if playlist not in loaded}
		for playlist in playlists:
			# Playlists are found by name, regardless of the case. Another one would replace the tracks of the first.
			if playlist.num_tracks > 0:
				if playlist.name.casefold() in names:
					self.logger.warning('Skipping playlist {} with {} tracks, because another one has the same name'.format(
						playlist.name, playlist.num_tracks))
					continue
				names.add(playlist.name.casefold())
			playlist_pairs.append(PlaylistPair(self.source_player, self.destination_player, playlist, self.file_index, matches))

		if self.options.dry:
			self.logger.info('Running a DRY RUN. No changes will be propagated!')

		self.logger.info('Synchronizing {} playlists'.format(len(playlist_pairs)))
		for position, pair in enumerate(playlist_pairs):
			try:
				# If the lookup fails, the playlist must not be synchronized, because it would be created a second time
				pair.match()
				if not pair.sync():
					self.failed_playlists += 1
			except PlexApiException as e:
				self.logger.error('Failed to synchronize playlist {}: {}'.format(pair.local.name, e))
				self.failed_playlists += 1
			except OSError as e:  # includes all connection errors; do not wait for a timeout for every playlist
				self.logger.error('Failed to synchronize playlist {}, skipping the remaining playlists: {}'.format(pair.local.name, e))
				self.failed_playlists += len(playlist_pairs) - position
				break


def star_rating(value):
	"""Converts a command line argument to a number of stars"""
	try:
		stars = float(value)
	except ValueError:
		stars = 0
	if not 0.5 <= stars <= 5 or stars * 2 % 1 != 0:
		raise argparse.ArgumentTypeError('{} is not a rating from 0.5 to 5 stars in steps of 0.5'.format(value))
	return stars


def parse_args():
	parser = configargparse.ArgumentParser(default_config_files=['./config.ini'], description='Synchronizes ID3 music ratings with a Plex media-server')
	parser.add_argument('--dry', action='store_true', help='Does not apply any changes')
	parser.add_argument('--reverse', action='store_true', help='Syncs ratings from Plex to local player')
	parser.add_argument('--sync', nargs='*', default=['tracks'], help='Selects which items to sync: one or more of [tracks, playlists]')
	parser.add_argument('--skip-playlists', '--skip_playlists', nargs='*', default=DEFAULT_SKIP_PLAYLISTS, metavar='NAME', dest='skip_playlists', help='Names of playlists that are not synchronized. Default: the random selections of MediaMonkey and Accessible Tracks')
	parser.add_argument('--include-unrated', '--include_unrated', nargs='?', const=0.5, type=star_rating, metavar='STARS', dest='include_unrated', help='Also rates tracks in Plex that have no rating in either player, with this many stars (0.5 if not specified)')
	parser.add_argument('--log', default='info', help='Sets the logging level')
	parser.add_argument('--passwd', type=str, help='The password for the plex user. NOT RECOMMENDED TO USE!')
	parser.add_argument('--player', default='MediaMonkey', type=str, help='Media player to synchronize with Plex')
	parser.add_argument('--db-path', '--db_path', type=str, dest='db_path', help='Path to MediaMonkey database (MM.DB). Auto-detected if not specified.')
	parser.add_argument('--server', type=str, required=True, help='The name of the plex media server')
	parser.add_argument('--username', type=str, required=True, help='The plex username')
	parser.add_argument('--token', type=str, help='Plex API token.  See https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/ for information on how to find your token')

	return parser.parse_args()


if __name__ == "__main__":
	locale.setlocale(locale.LC_ALL, '')
	args = parse_args()
	sync_agent = PlexSync(args)
	sync_agent.sync()
