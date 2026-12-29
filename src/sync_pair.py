import abc
from difflib import SequenceMatcher
from enum import Enum, auto
import logging
import re
import unicodedata

from .file_index import FileIndex
from .MediaPlayer import MediaPlayer
from .sync_items import AudioTag


def similarity_ratio(a, b):
	"""
	Determines how similar two texts are. A missing text (None) is similar to nothing.
	:returns a similarity rating [0, 100]
	:rtype: int
	"""
	if a is None or b is None:
		return 0
	return round(100 * SequenceMatcher(None, a, b).ratio())


def word_set_ratio(a, b):
	"""Like similarity_ratio, but ignores the order of words, and is 100 if one text contains all words of the other"""
	a, b = set(a.split()), set(b.split())
	common = ' '.join(sorted(a & b))
	all_a, all_b = (' '.join([common] + sorted(words)).strip() for words in (a - b, b - a))
	scores = [similarity_ratio(all_a, all_b)]
	if common:
		scores += [similarity_ratio(common, all_a), similarity_ratio(common, all_b)]
	return max(scores)


def normalize_name(name, drop_article=True):
	"""Reduces a name to what matters for comparing it: no case, accents, punctuation or leading article"""
	text = re.sub("['`\u2018\u2019\u02bc]", '', unicodedata.normalize('NFKC', name).casefold()).replace('&', ' and ')
	# Only drop accents of Latin letters; in other scripts the marks make a different letter
	text = unicodedata.normalize('NFC', re.sub('([a-z])[\u0300-\u036f]+', r'\1', unicodedata.normalize('NFKD', text)))
	words = ''.join(' ' if unicodedata.category(c)[0] in 'PS' else c for c in text).split()
	if drop_article and len(words) > 1 and words[0] == 'the':
		words = words[1:]
	return ' '.join(words) or name.strip()


def split_artists(name):
	"""Splits a credit such as 'A; B feat. C' into the normalized names of the individual artists"""
	parts = re.split(r'[;,/&]|\b(?:and|feat|ft|featuring)\b\.?', name, flags=re.IGNORECASE)
	return [normalize_name(part) for part in parts if part.strip()] or [normalize_name(name)]


def normalize_album(name):
	"""Normalizes an album name without additions such as '(Deluxe)' or '[Original Motion Picture Soundtrack]', but with '(Vol. 1)'"""
	def drop_addition(match):
		return match.group() if re.search(r'\b(?:vol|volume|part|pt)\b', match.group(), re.IGNORECASE) else ' '
	return normalize_name(re.sub(r'\([^)]*\)|\[[^]]*\]', drop_addition, name).strip() or name)


# A credit names the film or guest artists, for example '(From "Film")', '[feat. Artist]' or a trailing 'feat. Artist'
BRACKETED_CREDIT = re.compile(
	r'[(\[]\s*(?:from|feat|ft|featuring|original motion picture|original soundtrack)\b'
	r'(?:[^()\[\]]|[(\[][^()\[\]]*[)\]])*[)\]]', re.IGNORECASE)
# Not a credit: '6 Ft. Under', 'A Great Feat' or 'Letter - From Me'
TRAILING_CREDIT = re.compile(
	r'\s-\s*from\s+["\'\u201c\u2018].*$|(?:\s(?:-\s*)?(?:feat|featuring)|(?<!\d)\s(?:-\s*)?ft)\b\.?\s*\w.*$', re.IGNORECASE)
VERSION = re.compile(
	r'\b(?:remix|rmx|mix|live|reprise|unplugged|acoustic|instrumental|karaoke|version|edit|remaster|remastered|vault|cover|demo|'
	r'dub|medley|slowed|lofi|lo-fi|male|female|duet|part)\b', re.IGNORECASE)


def normalize_title(title):
	"""
	Normalizes a track title without credits. Additions that denote a different recording, like '(Remix)' or
	'(feat. Artist - Live)', stay.
	"""
	def drop_credit(match):
		return match.group() if VERSION.search(match.group()) else ' '
	text = unicodedata.normalize('NFKC', title)
	text = TRAILING_CREDIT.sub(drop_credit, BRACKETED_CREDIT.sub(drop_credit, text))
	return normalize_name(text.strip() or title, drop_article=False)


class SyncState(Enum):
	UNKNOWN = auto()
	UP_TO_DATE = auto()
	NEEDS_UPDATE = auto()
	CONFLICTING = auto()
	ERROR = auto()


class SyncPair(abc.ABC):
	source = None
	destination = None
	sync_state = SyncState.UNKNOWN

	def __init__(self, source_player, destination_player):
		# """
		# TODO: this is no longer true - not sure if it matters
		# :type local_player: MediaPlayer.MediaPlayer
		# :type remote_player: MediaPlayer.PlexPlayer
		# """
		self.source_player: MediaPlayer = source_player
		self.destination_player: MediaPlayer = destination_player

	@abc.abstractmethod
	def match(self):
		"""Tries to find a match on the destination player that matches the source replica as good as possible"""

	@abc.abstractmethod
	def resolve_conflict(self):
		"""Tries to resolve a conflict as good as possible and optionally prompts the user to resolve it manually"""

	@abc.abstractmethod
	def similarity(self, candidate):
		"""Determines the similarity of the source replica with the candidate replica"""

	@abc.abstractmethod
	def sync(self):
		"""
		Synchronizes the source and destination replicas
		:return flag indicating success
		:rtype: bool
		"""


class TrackPair(SyncPair):
	# Artist and album names at least this similar (0-100) count as the same.
	# Lower values accept different artists who share a surname.
	name_agreement_threshold = 90
	rating_source = 0.0
	rating_destination = 0.0

	def __init__(self, source_player, destination_player, source_track: AudioTag, file_index: FileIndex = None):
		# """
		# TODO: this is no longer true - not sure if it matters
		# :type local_player: MediaPlayer.MediaPlayer
		# :type remote_player: MediaPlayer.PlexPlayer
		# """
		super(TrackPair, self).__init__(source_player, destination_player)
		self.logger = logging.getLogger('PlexSync.TrackPair')
		self.source = source_track
		self.file_index = file_index  # of the destination player's library
		self.matched_by_file = False

	def albums_similarity(self, destination=None):
		"""
		Determines how similar two album names are. It takes into account different conventions for empty album names.
		:type destination: str
			optional album title to compare the album name of the source track with
		:returns a similarity rating [0, 100]
		:rtype: int
		"""
		if destination is None:
			destination = self.destination
		if self.both_albums_empty(destination=destination) or self.albums_agree(destination):
			return 100
		else:
			if self.destination_player.name() == "PlexPlayer":
				return similarity_ratio(self.source.album, destination.parentTitle)
			else:
				return similarity_ratio(self.source.album, destination.album)

	def both_albums_empty(self, destination=None):
		if destination is None:
			destination = self.destination
		if self.destination_player.name() == "PlexPlayer":
			return self.source_player.album_empty(self.source.album) and self.destination_player.album_empty(destination.parentTitle)
		else:
			return self.source_player.album_empty(self.source.album) and self.destination_player.album_empty(destination.album)

	def artists_similarity(self, candidate):
		"""
		Determines how similar the most similar artists of both tracks are, ignoring additional artists.
		On compilations the album artist is only a placeholder, so the track artists are compared as well.
		:returns a similarity rating [0, 100]
		:rtype: int
		"""
		return max((
			similarity_ratio(a, b)
			for source_artist in self.known_artists(self.source.artist, self.source.track_artist)
			for candidate_artist in self.candidate_artists(candidate)
			for a in split_artists(source_artist)
			for b in split_artists(candidate_artist)), default=0)

	@staticmethod
	def known_artists(*artists):
		return [artist for artist in artists if artist and artist.strip().lower() not in ('', 'various artists')]

	def candidate_artists(self, candidate):
		if self.destination_player.name() == "PlexPlayer":
			# Read via vars(), because plexapi reloads the track from the server when an attribute is None
			return self.known_artists(candidate.grandparentTitle, vars(candidate).get('originalTitle'))
		return self.known_artists(candidate.artist, candidate.track_artist)

	def candidate_album(self, candidate):
		return (candidate.parentTitle if self.destination_player.name() == "PlexPlayer" else candidate.album) or ''

	def albums_agree(self, candidate):
		"""Whether both albums are known and have the same name, apart from additions in parentheses"""
		album = self.candidate_album(candidate)
		if not self.source.album or not album or self.source_player.album_empty(self.source.album) or self.destination_player.album_empty(album):
			return False
		a, b = normalize_album(self.source.album), normalize_album(album)
		# Volumes of a series differ in nothing but their number
		return re.findall(r'\d+', a) == re.findall(r'\d+', b) and similarity_ratio(a, b) >= self.name_agreement_threshold

	def titles_agree(self, candidate):
		return normalize_title(self.source.title or '') == normalize_title(candidate.title or '')

	def is_same_recording(self, candidate):
		"""
		The title has to agree, because Plex also finds tracks whose title merely contains the searched one.
		Many songs share a title, so the artist or the album has to agree as well. A missing name agrees with nothing.
		Different artists on albums of the same name, like 'Greatest Hits', also need the same track number,
		unless one artist name contains the other, like 'Honey Singh' and 'Yo Yo Honey Singh'.
		Only if neither side has any artist or album, the title is enough.
		:rtype: bool
		"""
		if not self.titles_agree(candidate):
			return False
		if self.artists_similarity(candidate) >= self.name_agreement_threshold:
			return True
		source_artists = self.known_artists(self.source.artist, self.source.track_artist)
		candidate_artists = self.candidate_artists(candidate)
		if self.albums_agree(candidate):
			if not source_artists or not candidate_artists:
				return True
			number = candidate.index if self.destination_player.name() == "PlexPlayer" else candidate.track
			if number and self.source.track == number:
				return True
			return any(
				word_set_ratio(a, b) >= self.name_agreement_threshold
				for source_artist in source_artists for candidate_artist in candidate_artists
				for a in split_artists(source_artist) for b in split_artists(candidate_artist))
		album = self.candidate_album(candidate)
		no_albums = self.source.album in ('', None, self.source_player.album_empty_alias) and album in ('', self.destination_player.album_empty_alias)
		return no_albums and not source_artists and not candidate_artists

	def find_by_file(self):
		"""
		Finds the destination track that is stored in the same file. Known titles have to agree as well, because one
		file can contain several songs. If the size differs, the tags have to confirm that it is the same recording,
		because folders like 'Greatest Hits' and names like '01 Intro.mp3' are common.
		"""
		if self.file_index is None:
			return None
		for path, size in self.source.files:
			track, same_size = self.file_index.find(path, size)
			if track is None:
				continue
			if same_size:
				confirmed = not self.source.title or not track.title or self.titles_agree(track)
			else:
				confirmed = self.is_same_recording(track)
			if confirmed:
				return track
		return None

	def match(self, candidates=None, match_threshold=50):
		# TODO: threshold should be configurable
		if self.source is None:
			raise RuntimeError('Source track not set')

		if candidates is None:
			same_file = self.find_by_file()
			if same_file is not None:
				self.destination = same_file
				self.matched_by_file = True
				self.logger.debug('Found match by file for {}: {}'.format(self.source, self.destination_player.format(same_file)))
				self.compare_ratings()
				return 100

		if not self.source.title:
			self.sync_state = SyncState.ERROR
			self.logger.warning(f"Skipping track '{self.source}' stored at {self.source.file_path}, because it has no title.")
			return 0

		if candidates is None:
			candidates = self.destination_player.search_tracks(key="title", value=self.source.title)

		if len(candidates) == 0:
			self.sync_state = SyncState.ERROR
			self.logger.warning('No match found for {}'.format(self.source))
			return 0
		same_recordings = [candidate for candidate in candidates if self.is_same_recording(candidate)]
		if len(same_recordings) == 0:
			self.sync_state = SyncState.ERROR
			self.logger.warning('No match found for {}: none of the {} tracks found by title has the same title and an agreeing artist or album'.format(
				self.source, len(candidates)))
			return 0
		# On equal scores the last candidate wins, so put the most literal title and album name (the same edition) last
		candidates = sorted(same_recordings, key=lambda candidate: (
			similarity_ratio(self.source.title, candidate.title), similarity_ratio(self.source.album, self.candidate_album(candidate))))
		scores = [self.similarity(candidate) for candidate in candidates]
		score = max(scores)
		best = [candidate for candidate, value in zip(candidates, scores) if value == score][-1]
		if score < match_threshold:
			self.sync_state = SyncState.ERROR
			self.logger.debug('Score of best candidate {} is too low: {} < {}'.format(
				self.destination_player.format(best), score, match_threshold
			))
			return 0

		self.destination = best
		self.logger.debug('Found match with score {} for {}: {}'.format(
			score, self.source, self.destination_player.format(self.destination)
		))
		if score != 100:
			self.logger.info('Found match with score {} for {}: {}'.format(
				score, self.source, self.destination_player.format(self.destination)
			))

		self.compare_ratings()
		return score

	def compare_ratings(self):
		"""Reads the ratings of the matched tracks and sets the sync state accordingly"""
		self.rating_source = self.source.rating

		# TODO make this a class method so that all code to get rating is standard
		if self.destination_player.name() == "PlexPlayer":
			self.rating_destination = self.destination_player.get_normed_rating(self.destination.userRating)
		else:
			self.rating_destination = self.destination.rating

		if self.rating_source == self.rating_destination:
			self.sync_state = SyncState.UP_TO_DATE
		elif self.rating_source == 0.0 or self.rating_destination == 0.0:
			self.sync_state = SyncState.NEEDS_UPDATE
		elif self.rating_source != self.rating_destination:
			self.sync_state = SyncState.CONFLICTING
			self.logger.warning('Found match with conflicting ratings: {} (Source: {} | Destination: {})'.format(
				self.source, self.rating_source, self.rating_destination)
			)

	def resolve_conflict(self):
		prompt = {
			"1": "{}: ({}) - Rating: {}".format(self.source_player.name(), self.source, self.rating_source),
			"2": "{}: ({}) - Rating: {}".format(self.destination_player.name(), self.destination, self.rating_destination),
			"3": "New rating",
			"4": "Skip",
			"5": "Cancel resolving conflicts",
		}
		choose = True
		while choose:
			choose = False
			for key in prompt:
				print('\t[{}]: {}'.format(key, prompt[key]))

			choice = input('Select how to resolve conflicting rating: ')
			if choice == '1':
				# apply source rating to destination
				self.destination_player.update_rating(self.destination, self.rating_source)
				return True
			elif choice == '2':
				# apply destination rating to source
				self.source_player.update_rating(self.source, self.rating_destination)
				return True
			elif choice == '3':
				# apply new rating to source and destination
				new_rating = input('Please enter a rating between 0 and 10: ')
				try:
					new_rating = int(new_rating) / 10
					if new_rating < 0:
						raise Exception('Ratings below 0 not allowed')
					elif new_rating > 1:
						raise Exception('Ratings above 10 not allowed')
				except Exception as e:
					print('Error:', e)
					print('Rating {} is not a valid rating, please choose an integer between 0 and 10'.format(new_rating))
					choose = True
				else:
					self.destination_player.update_rating(self.destination, new_rating)
					self.source_player.update_rating(self.source, new_rating)
					return True
			elif choice == '4':
				return True
			elif choice == '5':
				return False
			else:
				print('{} is not a valid choice, please try again.'.format(choice))
				choose = True

		print('you chose {} which is {}'.format(choice, prompt[choice]))
		return NotImplemented

	def similarity(self, candidate):
		"""
		Determines the matching similarity of @candidate with the source query track
		:type candidate: Track
		:returns a similarity rating [0.0, 100.0]
		:rtype: float
		"""
		if self.destination_player.name() == "PlexPlayer":
			track_number = candidate.index
		else:
			track_number = candidate.track
		scores = [
			100. if self.titles_agree(candidate) else similarity_ratio(self.source.title, candidate.title),
			self.artists_similarity(candidate),
			100. if self.source.track == track_number else 0.,
			self.albums_similarity(destination=candidate)]
		return sum(scores) / len(scores)

	def sync(self, force=False):
		if self.rating_destination <= 0.0 or force:
			# Propagate the rating of the source track to the destination track
			self.destination_player.update_rating(self.destination, self.rating_source)
		else:
			return False
		return True


class PlaylistPair(SyncPair):
	# TODO: finish implementing playlist sync for MediaMonkey -> Plexfo
	destination = None

	def __init__(self, source_player, destination_player, local_playlist, file_index: FileIndex = None, matches: dict = None):
		"""
		:type source_player: MediaPlayer.MediaPlayer
		:type destination_player: MediaPlayer.PlexPlayer
		:type local_playlist: Playlist
		:param matches: remote tracks found so far by local track ID, shared between playlists
		"""
		super(PlaylistPair, self).__init__(source_player, destination_player)
		self.logger = logging.getLogger('PlexSync.TrackPair')
		self.local = local_playlist
		self.file_index = file_index
		self.matches = {} if matches is None else matches

	def match(self):
		"""
		If the local playlist does not exist on the remote player, create it
		:return: None
		"""
		self.destination = self.destination_player.find_playlist(title=self.local.name)

	def resolve_conflict(self):
		raise NotImplementedError

	def similarity(self, candidate):
		raise NotImplementedError

	def find_remote_track(self, track):
		track_id = getattr(track, 'ID', None)
		if track_id not in self.matches or track_id is None:
			pair = TrackPair(self.source_player, self.destination_player, track, self.file_index)
			pair.match()
			self.matches[track_id] = pair.destination
		return self.matches[track_id]

	def sync(self):
		"""
		Makes the remote playlist identical to the local one, including the order unless it is random. This is one-way: tracks that only
		exist in the remote playlist are removed from it.
		:return: flag indicating success, False if the remote playlist is different afterwards
		:rtype: bool
		"""
		self.logger.info('Synchronizing playlist {}'.format(self.local.name))
		remote_tracks = [track for track in map(self.find_remote_track, self.local.tracks) if track is not None]
		if len(remote_tracks) < self.local.num_tracks:
			self.logger.warning('{} of {} tracks of playlist {} were not found and are left out'.format(
				self.local.num_tracks - len(remote_tracks), self.local.num_tracks, self.local.name))

		if not remote_tracks:
			self.logger.warning('Leaving playlist {} unchanged, because there are no tracks to put in it'.format(self.local.name))
			return True
		if self.destination is None:
			self.destination = self.destination_player.create_playlist(self.local.name, remote_tracks)
			if self.destination is None:  # dry run
				return True
		# A new playlist may not contain all tracks yet
		return self.destination_player.update_playlist(self.destination, remote_tracks, keep_order=not self.local.is_random)
