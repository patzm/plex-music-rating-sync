import abc
from bisect import bisect_left
from collections import Counter, defaultdict, deque
import logging
import getpass
import json
import pathlib
import re
import sys
import os
import sqlite3
import plexapi.playlist
import plexapi.audio
from plexapi.exceptions import BadRequest, NotFound, PlexApiException, Unauthorized
from plexapi.myplex import MyPlexAccount
import time
from typing import List, Optional, Union

from .media_server import MediaServer, MediaServerError
from .sync_items import AudioTag, Playlist


def read_only_uri(path):
	"""
	:param path: path to a SQLite database
	:return: URI that opens it without write access
	"""
	uri = pathlib.Path(path).absolute().as_uri()
	if not uri.startswith('file:///'):  # a network share: SQLite does not accept a server name in this place
		uri = uri.replace('file://', 'file:////', 1)
	return uri + '?mode=ro'


class MediaPlayer(abc.ABC):
	album_empty_alias = ''
	dry_run = False
	reverse = False
	rating_maximum = 5
	failed_updates = 0  # number of ratings that could not be written

	@staticmethod
	@abc.abstractmethod
	def name():
		"""
		The name of this media player
		:return: name of this media player
		:rtype: str
		"""
		return ''

	@staticmethod
	@abc.abstractclassmethod
	def format(track):
		# TODO maybe makes more sense to create a track class and make utility functions for __str__, artist, album, title, etc
		# but having to know what player you are working with up front wasn't workable
		"""
		Returns a formatted representation of a track in the format of
		artist name - album name - track title
		"""
		return NotImplementedError

	def album_empty(self, album):
		if not isinstance(album, str):
			return False
		return album == self.album_empty_alias

	def connect(self, *args, **kwargs):
		return NotImplemented

	@abc.abstractmethod
	def create_playlist(self, title: str, tracks: List[object]):
		"""
		Creates a playlist unless in dry run
		"""

	@staticmethod
	def get_5star_rating(rating):
		return rating * 5

	def get_native_rating(self, normed_rating):
		# Both native scales are integers; round so 0.55*100 doesn't store 55.00000000000001
		return int(round(normed_rating * self.rating_maximum))

	def get_normed_rating(self, rating: Optional[float]):
		if (rating or 0) <= 0:
			rating = 0
		return rating / self.rating_maximum

	@abc.abstractmethod
	def read_playlists(self):
		"""

		:return: a list of all playlists that exist, including automatically generated playlists
		:rtype: list<Playlist>
		"""

	@abc.abstractmethod
	def read_track_metadata(self, track) -> AudioTag:
		"""

		:param track: The track for which to read the metadata.
		:return: The metadata stored in an audio tag instance.
		"""

	@abc.abstractmethod
	def read_all_tracks(self):
		"""
		:return: all tracks of the music library, in the same form in which search_tracks finds them by title
		"""

	def track_files(self, track):
		"""
		:return: the files of a track found by this player
		:rtype: list of (path, size in bytes)
		"""
		return track.files

	@abc.abstractmethod
	def find_playlist(self, **nargs):
		"""

		:param nargs:
		:return: a list of playlists matching the search parameters
		:rtype: list<Playlist>
		"""

	@abc.abstractmethod
	def search_tracks(self, key: str, value: Union[bool, str]) -> List[AudioTag]:
		"""Search the MediaMonkey music library for tracks matching the artist and track title.

		:param key: The search mode. Valid modes are:

			* *rating*  -- Search for tracks that have a rating.
			* *title*   -- Search by track title.
			* *query*   -- MediaMonkey query string, free form.

		:param value: The value to search for.

		:return: a list of matching tracks
		:rtype: list<sync_items.AudioTag>
		"""
		pass

	@abc.abstractmethod
	def update_playlist(self, playlist, tracks: List[object], keep_order=True) -> bool:
		"""
		Makes the playlist contain exactly these tracks in this order, unless in dry run
		:param playlist: The playlist native to this player that shall be updated
		:param tracks: The tracks native to this player
		:param keep_order: whether the order matters. Otherwise new tracks are added at the end.
		:return: whether the playlist is as requested
		"""

	@abc.abstractmethod
	def update_rating(self, track, rating):
		"""Updates the rating of the track, unless in dry run"""

	def __hash__(self):
		return hash(self.name().lower())

	def __eq__(self, other):
		if not isinstance(other, type(self)):
			return NotImplemented
		return other.name().lower() == self.name().lower()


class MediaMonkey(MediaPlayer):
	rating_maximum = 100

	def __init__(self):
		super(MediaMonkey, self).__init__()
		self.logger = logging.getLogger('PlexSync.MediaMonkey')
		self.conn = None
		self.cursor = None
		self.db_path = None
		self.read_only = True

	@staticmethod
	def name():
		return 'MediaMonkey'

	@staticmethod
	def format(track):
		# TODO maybe makes more sense to create a track class and make utility functions for __str__, artist, album, title, etc
		return ' - '.join([track.artist, track.album, track.title])

	def connect(self, db_path=None, *args, **kwargs):
		"""
		Connect to MediaMonkey database
		:param db_path: Path to MM.DB file. If None, attempts to auto-detect.
		"""
		self.logger.info('Connecting to local player {} database'.format(self.name()))
		
		# Auto-detect database location if not provided
		if db_path is None:
			db_path = self._detect_database()
		
		if db_path is None or not os.path.exists(db_path):
			self.logger.error('MediaMonkey database not found. Please specify the path with --db-path.')
			self.logger.error('Typical locations:')
			self.logger.error('  MediaMonkey 4.x: %APPDATA%\\MediaMonkey\\MM.DB')
			self.logger.error('  MediaMonkey 5.x: %APPDATA%\\MediaMonkey5\\MM5.DB')
			sys.exit(1)
		
		try:
			self.db_path = db_path
			# Open in read-only mode to prevent corruption and allow concurrent access
			self.conn = sqlite3.connect(read_only_uri(db_path), uri=True)
			self.conn.row_factory = sqlite3.Row  # Access columns by name
			self.cursor = self.conn.cursor()
			self.logger.info('Successfully connected to MediaMonkey database')
			
			# Verify database structure
			self.cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='Songs'")
			if not self.cursor.fetchone():
				self.logger.error('Invalid MediaMonkey database: Songs table not found')
				sys.exit(1)
		except Exception as e:
			self.logger.error('Failed to connect to MediaMonkey database: {}'.format(e))
			sys.exit(1)

	def _detect_database(self):
		"""
		Find the MediaMonkey database in the standard locations.
		An old database stays behind after upgrading MediaMonkey, so the most recently modified one is used.
		:return: path to the database, or None if there is none
		"""
		appdata = os.getenv('APPDATA')
		if not appdata:
			return None
		mm4_path = os.path.join(appdata, 'MediaMonkey', 'MM.DB')
		mm5_path = os.path.join(appdata, 'MediaMonkey5', 'MM5.DB')
		found = sorted((p for p in (mm4_path, mm5_path) if os.path.exists(p)), key=os.path.getmtime, reverse=True)
		if not found:
			return None

		db_path = found[0]
		if db_path == mm4_path:
			self.logger.info('Found MediaMonkey 4.x database at: {}'.format(db_path))
		else:
			self.logger.warning('Found MediaMonkey 5.x database at: {}. MediaMonkey 5 support is experimental.'.format(db_path))
		for ignored in found[1:]:
			self.logger.warning('Ignoring the less recently modified database at: {}. Use --db-path to select it.'.format(ignored))
		return db_path

	def create_playlist(self, title, tracks):
		raise NotImplementedError

	def find_playlist(self, **nargs):
		raise NotImplementedError

	def read_child_playlists(self, parent_id, parent_name=''):
		"""
		Recursively read child playlists from database
		:param parent_id: Parent playlist ID (0 for root)
		:param parent_name: Parent playlist name for hierarchy
		:rtype: list<Playlist>
		"""
		playlists = []
		
		# Query child playlists. The column's own IUNICODE collation only exists inside MediaMonkey.
		# Some columns are missing in older versions.
		query = """
			SELECT *
			FROM Playlists
			WHERE ParentPlaylist = ?
			ORDER BY PlaylistName COLLATE NOCASE
		"""
		self.cursor.execute(query, (parent_id,))
		
		for row in self.cursor.fetchall():
			playlist_id = row['IDPlaylist']
			playlist_name = row['PlaylistName']
			is_auto = bool(row['isAutoPlaylist'])
			
			playlist = Playlist(playlist_name, parent_name=parent_name)
			playlist.is_auto_playlist = is_auto
			playlist.guid = row['GUID'] if 'GUID' in row.keys() else None
			playlist.is_random = is_auto and self._is_random(row)
			playlists.append(playlist)
			
			if is_auto:
				self.logger.debug('Tracks of auto playlist {} are not in the database'.format(playlist.name))
			else:
				# Read tracks for this playlist
				track_query = """
					SELECT s.ID, s.SongTitle, s.Artist, s.Album, s.TrackNumber, s.Rating, s.SongPath, s.FileLength
					FROM Songs s
					INNER JOIN PlaylistSongs ps ON s.ID = ps.IDSong
					WHERE ps.IDPlaylist = ?
					ORDER BY ps.SongOrder
				"""
				self.cursor.execute(track_query, (playlist_id,))
				for track_row in self.cursor.fetchall():
					playlist.tracks.append(self._row_to_audiotag(track_row))
			
			# Recursively read child playlists
			child_playlists = self.read_child_playlists(playlist_id, playlist.name)
			playlists.extend(child_playlists)
		
		return playlists

	@staticmethod
	def _is_random(row):
		"""Whether the rules of an automatic playlist shuffle the tracks, at least those that are equal otherwise"""
		columns = row.keys()
		try:
			if 'QueryDataJSON' in columns and row['QueryDataJSON']:
				return any(order['field'] == 'random' for order in json.loads(row['QueryDataJSON']).get('sortOrders', []))
			return '%RANDOM%' in row['QueryData']  # version 4
		except (AttributeError, IndexError, KeyError, TypeError, ValueError):
			return True  # not known, so do not rely on the order

	def _find_media_server(self) -> Optional[MediaServer]:
		try:
			self.cursor.execute('SELECT Port FROM MediaServers WHERE Enabled = 1 ORDER BY ID')
			row = self.cursor.fetchone()
		except sqlite3.OperationalError:  # the table is missing in older versions
			return None
		return MediaServer(row['Port']) if row else None

	def load_auto_playlists(self, playlists: List[Playlist]) -> List[Playlist]:
		"""
		Reads the tracks of automatic playlists from the media server of MediaMonkey, because the database only has their rules
		:return: the playlists that could be read completely
		"""
		server = self._find_media_server()
		if server is None:
			self.logger.warning('Skipping {} automatic playlists: sharing is switched off in MediaMonkey (Tools > Options > Media Sharing)'.format(len(playlists)))
			return []
		self.logger.info('Reading {} automatic playlists from the running MediaMonkey'.format(len(playlists)))
		tracks = {track.ID: track for track in self.read_all_tracks()}
		loaded = []
		for position, playlist in enumerate(playlists):
			if not playlist.guid:
				self.logger.warning('Skipping automatic playlist {}: it has no GUID in the database'.format(playlist.name))
				continue
			try:
				playlist.tracks = [tracks[song_id] for song_id in server.read_playlist(playlist.guid)]
				loaded.append(playlist)
			except MediaServerError as e:
				self.logger.warning('Skipping automatic playlist {}: {}'.format(playlist.name, e))
			except KeyError as e:
				self.logger.warning('Skipping automatic playlist {}: song {} is not in the database'.format(playlist.name, e))
			except OSError as e:
				self.logger.warning('Skipping {} automatic playlists, because MediaMonkey does not answer. Is it running? ({})'.format(
					len(playlists) - position, e))
				break
		return loaded

	def read_playlists(self):
		self.logger.info('Reading playlists from the {} player'.format(self.name()))
		# Start with root playlists (ParentPlaylist = 0)
		playlists = self.read_child_playlists(0)
		self.logger.info('Found {} playlists'.format(len(playlists)))
		return playlists

	def _row_to_audiotag(self, row) -> AudioTag:
		"""
		Convert database row to AudioTag object
		:param row: sqlite3.Row object
		:return: AudioTag instance
		"""
		artist = row['Artist'] or ''
		album = row['Album'] or ''
		title = row['SongTitle'] or ''
		file_path = row['SongPath'] or ''
		
		tag = AudioTag(artist=artist, album=album, title=title, file_path=file_path)
		tag.rating = self.get_normed_rating(row['Rating'])
		tag.ID = row['ID']
		tag.file_size = row['FileLength']
		# TrackNumber is a text column with values such as '7', '07' or '7/12'; Plex uses integers
		number = re.match(r'\s*(\d+)', str(row['TrackNumber'] or ''))
		tag.track = int(number.group(1)) if number else 0
		return tag

	def read_track_metadata(self, track) -> AudioTag:
		"""
		Read track metadata from database by ID
		:param track: AudioTag with ID set, or integer ID
		:return: AudioTag with full metadata
		"""
		track_id = track.ID if isinstance(track, AudioTag) else track
		
		query = """
			SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath, FileLength
			FROM Songs
			WHERE ID = ?
		"""
		self.cursor.execute(query, (track_id,))
		row = self.cursor.fetchone()
		
		if row:
			return self._row_to_audiotag(row)
		else:
			self.logger.warning('Track with ID {} not found in database'.format(track_id))
			return None

	def read_all_tracks(self) -> List[AudioTag]:
		self.cursor.execute("""
			SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath, FileLength
			FROM Songs
			ORDER BY ID
		""")
		return [self._row_to_audiotag(row) for row in self.cursor.fetchall()]

	def read_unrated_tracks(self) -> List[AudioTag]:
		"""
		:return: all tracks without a rating (-1), but not those deliberately rated with zero stars (0)
		"""
		self.cursor.execute("""
			SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath, FileLength
			FROM Songs
			WHERE Rating IS NULL OR Rating < 0
			ORDER BY ID
		""")
		return [self._row_to_audiotag(row) for row in self.cursor.fetchall()]

	def search_tracks(self, key: str, value: Union[bool, str]) -> List[AudioTag]:
		"""
		Search for tracks in MediaMonkey database
		:param key: Search mode ('title' or 'rating')
		:param value: Search value
		:return: List of matching AudioTag objects
		"""
		if not value:
			raise ValueError(f"value can not be empty.")
		
		tags = []
		
		if key == "title":
			# Search by exact title
			query = """
				SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath, FileLength
				FROM Songs
				WHERE SongTitle = ? COLLATE NOCASE
			"""
			self.logger.debug(f'Searching for tracks with title: {value}')
			self.cursor.execute(query, (value,))
			
		elif key == "rating":
			if value is not True:
				raise ValueError('Only value=True (all rated tracks) is supported for key "rating".')
			query = """
				SELECT ID, SongTitle, Artist, Album, TrackNumber, Rating, SongPath, FileLength
				FROM Songs
				WHERE Rating > 0
			"""
			self.logger.info('Reading tracks from the {} player'.format(self.name()))
			self.cursor.execute(query)
			
		else:
			raise KeyError(f"Invalid search mode {key}.")
		
		# Fetch results and convert to AudioTag objects
		for row in self.cursor.fetchall():
			tags.append(self._row_to_audiotag(row))
		
		self.logger.info(f'Found {len(tags)} tracks.')
		return tags

	def update_playlist(self, playlist, tracks, keep_order=True):
		raise NotImplementedError

	def update_rating(self, track, rating):
		"""
		Update track rating in MediaMonkey database
		Note: Requires write access - database should not be opened in read-only mode
		:param track: AudioTag with ID set
		:param rating: Normalized rating (0-1)
		"""
		self.logger.debug('Updating rating of track "{}" to {} stars'.format(
			self.format(track), self.get_5star_rating(rating))
		)
		if not self.dry_run:
			try:
				# connect() opens the database read-only; reopen it writable on first write.
				# Open the new connection before closing the old one, so a failure leaves a usable connection.
				if self.read_only:
					new_conn = sqlite3.connect(self.db_path)
					new_conn.row_factory = sqlite3.Row
					self.conn.close()
					self.conn = new_conn
					self.cursor = self.conn.cursor()
					self.read_only = False
				
				native_rating = self.get_native_rating(rating)
				query = """
					UPDATE Songs
					SET Rating = ?
					WHERE ID = ?
				"""
				self.cursor.execute(query, (native_rating, track.ID))
				if self.cursor.rowcount == 0:
					raise LookupError('track ID {} does not exist'.format(track.ID))
				self.conn.commit()
				track.rating = rating
				self.logger.debug('Successfully updated rating for track ID {}'.format(track.ID))
				
			except Exception as e:
				self.failed_updates += 1
				hint = ' (Is MediaMonkey running?)' if isinstance(e, sqlite3.OperationalError) else ''
				self.logger.error('Failed to update rating of track "{}": {}{}'.format(self.format(track), e, hint))
				try:
					self.conn.rollback()
				except sqlite3.Error:
					pass
	
	def __del__(self):
		"""Close database connection on cleanup"""
		if hasattr(self, 'conn') and self.conn:
			self.conn.close()


class PlexPlayer(MediaPlayer):
	# TODO logging needs to be updated to reflect whether Plex is source or destination
	maximum_connection_attempts = 3
	rating_maximum = 10
	album_empty_alias = '[Unknown Album]'
	playlist_batch_size = 100  # tracks per request, because they are part of the URL

	def __init__(self):
		super(PlexPlayer, self).__init__()
		self.logger = logging.getLogger('PlexSync.PlexPlayer')
		self.account = None
		self.plex_api_connection = None
		self.music_library = None

	@staticmethod
	def name():
		return 'PlexPlayer'

	@staticmethod
	def format(track):
		# TODO maybe makes more sense to create a track class and make utility functions for __str__, artist, album, title, etc
		if isinstance(track, AudioTag):
			return ' - '.join([track.artist, track.album, track.title])
		# track.artist() and track.album() would each send a request to the server, and so does reading an empty attribute
		return ' - '.join([vars(track).get(name) or '' for name in ('grandparentTitle', 'parentTitle', 'title')])

	def connect(self, server, username, password='', token=''):
		self.logger.info(f'Connecting to the Plex Server {server} with username {username}.')
		connection_attempts_left = self.maximum_connection_attempts
		while connection_attempts_left > 0:
			time.sleep(1)  # important. Otherwise, the above print statement can be flushed after
			if (not password) & (not token):
				password = getpass.getpass()
			try:
				if (password):
					self.account = MyPlexAccount(username=username, password=password)
				elif (token):
					self.account = MyPlexAccount(username=username, token=token)
				break
			except NotFound:
				print(f'Username {username}, password or token wrong for server {server}.')
				password = ''
				connection_attempts_left -= 1
			except Unauthorized as error:
				if not password:
					self.logger.error('The Plex token was rejected: {}'.format(error))
					sys.exit(1)
				self.logger.warning('Failed to sign in as {}: {}. With two-factor authentication, use --token instead.'.format(username, error))
				password = ''  # ask again instead of repeating the wrong password
				connection_attempts_left -= 1
			except BadRequest as error:
				self.logger.warning('Failed to connect: {}'.format(error))
				connection_attempts_left -= 1
		if connection_attempts_left == 0 or self.account is None:
			self.logger.error('Exiting after {} failed attempts ...'.format(self.maximum_connection_attempts))
			sys.exit(1)

		self.logger.info('Connecting to remote player {} on the server {}'.format(self.name(), server))
		try:
			self.plex_api_connection = self.account.resource(server).connect(timeout=5)
			self.logger.info('Successfully connected')
		except NotFound:
			# This also happens if the user is not the owner of the server
			self.logger.error('Error: Unable to connect')
			sys.exit(1)

		self.logger.info('Looking for music libraries')
		music_libraries = {
			section.key:
				section for section
				in self.plex_api_connection.library.sections()
				if section.type == 'artist'}

		if len(music_libraries) == 0:
			self.logger.error('No music library found')
			sys.exit(1)
		elif len(music_libraries) == 1:
			self.music_library = list(music_libraries.values())[0]
			self.logger.debug('Found 1 music library')
		else:
			print('Found multiple music libraries:')
			for key, library in music_libraries.items():
				print('\t[{}]: {}'.format(key, library.title))

			choice = input('Select the library to sync with: ')
			self.music_library = music_libraries[int(choice)]

	def read_track_metadata(self, track: plexapi.audio.Track) -> AudioTag:
		files = self.track_files(track) or [(None, None)]
		tag = AudioTag(artist=track.grandparentTitle or '', album=track.parentTitle or '', title=track.title or '', file_path=files[0][0])
		tag.file_size = files[0][1]
		tag.other_files = files[1:]
		tag.rating = self.get_normed_rating(track.userRating)
		tag.track = track.index
		# Read via vars(), because plexapi reloads the track from the server when an attribute is None
		tag.track_artist = vars(track).get('originalTitle') or ''
		tag.ID = track.key
		return tag

	def track_files(self, track: plexapi.audio.Track):
		return [(part.file, part.size) for media in track.media for part in media.parts]

	def read_all_tracks(self) -> List[plexapi.audio.Track]:
		return self.music_library.searchTracks()

	def create_playlist(self, title, tracks: List[plexapi.audio.Track]) -> Optional[plexapi.playlist.Playlist]:
		self.logger.info('Creating playlist {} on the server'.format(title))
		if self.dry_run:
			return None
		else:
			if tracks is None or len(tracks) == 0:
				self.logger.warning('Playlist {} can not be created without supplying at least one track. Skipping.'.format(title))
				return None
			# The caller adds the others with update_playlist
			return self.plex_api_connection.createPlaylist(title=title, items=tracks[:self.playlist_batch_size])

	def read_playlists(self):
		raise NotImplementedError

	def find_playlist(self, **kwargs) -> Optional[plexapi.playlist.Playlist]:
		"""

		:param kwargs:
			See below

		:keyword Arguments:
			* *title* (``str``) -- Playlist name

		:return: a list of matching playlists
		:rtype: list<Playlist>
		"""
		title = kwargs['title']
		try:
			return self.plex_api_connection.playlist(title)
		except NotFound:
			self.logger.debug('Playlist {} not found on the remote player'.format(title))
			return None

	def search_tracks(self, key: str, value: Union[bool, str]) -> List[AudioTag]:
		if not value:
			raise ValueError(f"value can not be empty.")
		if key == "title":
			matches = self.music_library.searchTracks(title=value)
			n_matches = len(matches)
			s_matches = f"match{'es' if n_matches > 1 else ''}"
			self.logger.debug(f'Found {n_matches} {s_matches} for query title={value}')
		elif key == "rating":
			if value is True:
				value = "0"
			matches = self.music_library.searchTracks(**{'track.userRating!': value})
			tags = []
			counter = 0
			for x in matches:
				tags.append(self.read_track_metadata(x))
				counter += 1
			self.logger.info('Found {} tracks with a rating > 0 that need syncing'.format(counter))
			matches = tags
		else:
			raise KeyError(f"Invalid search mode {key}.")
		return matches

	def update_playlist(self, playlist: plexapi.playlist.Playlist, tracks: List[plexapi.audio.Track], keep_order=True) -> bool:
		if playlist.smart or playlist.playlistType != 'audio':
			raise BadRequest('{} is not a plain music playlist in Plex'.format(playlist.title))
		def is_identical():
			existing = [entry.key for entry in playlist.items()]
			return existing == wanted if keep_order else Counter(existing) == Counter(wanted)

		tracks = list({track.key: track for track in tracks}.values())  # Plex ignores repeated tracks
		wanted = [track.key for track in tracks]
		entries = playlist.items()
		if is_identical():
			self.logger.debug('Playlist {} is up to date'.format(playlist.title))
			return True

		missing, surplus = [], []
		available = Counter(entry.key for entry in entries)
		for track in tracks:
			if available[track.key] > 0:
				available[track.key] -= 1
			else:
				missing.append(track)
		for entry in reversed(entries):
			if available[entry.key] > 0:
				available[entry.key] -= 1
				surplus.append(entry)
		self.logger.info('Updating playlist {}: {} tracks to add, {} to remove{}'.format(
			playlist.title, len(missing), len(surplus), ', order is adjusted if needed' if keep_order else ''))
		if self.dry_run:
			return True

		# Add before removing, so that an interruption does not leave an empty playlist
		for start in range(0, len(missing), self.playlist_batch_size):
			self._add_to_playlist(playlist, missing[start:start + self.playlist_batch_size])
		playlist.reload()
		if not any(entry.key in wanted for entry in playlist.items()):
			self.logger.error('Leaving playlist {} as it is, because none of the tracks could be added'.format(playlist.title))
			return False
		for entry in surplus:
			self._edit_playlist_entry(playlist, entry, remove=True)
		playlist.reload()
		if keep_order:
			self._sort_playlist(playlist, wanted)
			playlist.reload()
		if not is_identical():
			self.logger.error('Playlist {} is not identical to the original'.format(playlist.title))
			return False
		return True

	def _add_to_playlist(self, playlist, tracks):
		try:
			playlist.addItems(tracks)
		except PlexApiException as e:
			if len(tracks) == 1:
				self.logger.error('Failed to add {} to playlist {}: {}'.format(self.format(tracks[0]), playlist.title, e))
				return
			for track in tracks:  # find out which one is refused
				self._add_to_playlist(playlist, [track])

	@staticmethod
	def _edit_playlist_entry(playlist, entry, remove=False, after=None):
		"""
		Removes the entry, or moves it behind another one, or to the start. Unlike the methods of plexapi, this does not
		search the playlist for the entry.
		"""
		server = playlist._server
		path = '{}/items/{}'.format(playlist.key, entry.playlistItemID)
		if remove:
			server.query(path, method=server._session.delete)
		else:
			server.query(path + '/move' + ('?after={}'.format(after.playlistItemID) if after is not None else ''), method=server._session.put)

	def _sort_playlist(self, playlist, wanted):
		"""Moves as few entries as possible, because each move is a request"""
		positions = defaultdict(deque)
		entries = playlist.items()
		for position, entry in enumerate(entries):
			positions[entry.key].append(position)
		order = [positions[key].popleft() for key in wanted if positions[key]]

		# Entries of the longest increasing subsequence are in the right order already
		ends, previous = [], {}
		for position in order:
			length = bisect_left(ends, position)
			previous[position] = ends[length - 1] if length > 0 else None
			ends[length:length + 1] = [position]
		in_order = set()
		position = ends[-1] if ends else None
		while position is not None:
			in_order.add(position)
			position = previous[position]

		after = None
		for position in order:
			if position not in in_order:
				self._edit_playlist_entry(playlist, entries[position], after=after)
			after = entries[position]

	def update_rating(self, track, rating):
		self.logger.debug('Updating rating of track "{}" to {} stars'.format(
			self.format(track), self.get_5star_rating(rating))
		)
		if not self.dry_run:
			try:
				track.edit(**{'userRating.value': self.get_native_rating(rating)})
				track.userRating = self.get_native_rating(rating)  # the library is only read once
			except AttributeError:
				song = [s for s in self.music_library.searchTracks(title=track.title) if s.key == track.ID][0]
				song.edit(**{'userRating.value': self.get_native_rating(rating)})
