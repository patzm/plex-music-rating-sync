from typing import List


class AudioTag(object):

	def __init__(self, artist='', album='', title='', file_path=None):
		self.album = album
		self.artist = artist
		self.track_artist = ''  # set when the track's own artist differs from the album artist
		self.title = title
		self.rating = 0
		self.file_path = file_path
		self.file_size = None  # in bytes
		self.other_files = []  # further (path, size) versions of the same track

	@property
	def files(self):
		return [(self.file_path, self.file_size)] + self.other_files

	def __str__(self):
		return ' - '.join([self.artist, self.album, self.title])


class Playlist(object):

	def __init__(self, name, parent_name=''):
		"""
		Initializes the playlist with a name
		:type name: str
		:type parent_name: str
		"""
		if parent_name != '':
			parent_name += '.'
		self.name = parent_name + name
		self.tracks: List[AudioTag] = []
		self.is_auto_playlist = False
		self.is_random = False  # whether the order has no meaning, because the player shuffles the tracks
		self.guid = None

	@property
	def num_tracks(self):
		return len(self.tracks)

	def __str__(self):
		return '{}: {} tracks'.format(self.name, self.num_tracks)
