from collections import defaultdict
import re
import unicodedata


class FileIndex:
	"""
	Finds the track of a player's library that is stored in the same file as a track of another player.

	Both players may see the same collection under different roots, like 'D:\\Music' and '/data/Music', so only the end
	of the path is compared. File hashes are not used, because they would require reading every file on both sides.
	"""

	def __init__(self, tracks):
		"""
		:param tracks: iterable of (track, files), where files is a list of (path, size in bytes)
		"""
		self.tracks = []
		self._by_size = defaultdict(set)
		self._by_folder = defaultdict(set)
		for position, (track, files) in enumerate(tracks):
			self.tracks.append(track)
			for path, size in files:
				if not path:
					continue
				folder, name = self._folder_and_name(path)
				self._by_folder[folder, name].add(position)
				if size:
					self._by_size[name, size].add(position)

	@staticmethod
	def _folder_and_name(path):
		parts = re.split(r'[\\/]+', unicodedata.normalize('NFC', path).casefold())
		return parts[-2] if len(parts) > 1 else '', parts[-1]

	def find(self, path, size):
		"""
		Looks for the only track whose file has the same name and size. The folder decides between several, and
		replaces the size if that differs, for example because tags were edited.
		:return: (track, whether the size is the same as well), or (None, False) if there is no single track
		"""
		if not path:
			return None, False
		folder, name = self._folder_and_name(path)
		same_size = self._by_size.get((name, size), set()) if size else set()
		same_folder = self._by_folder.get((folder, name), set())
		# If size and folder point to different files, neither can be trusted
		found = same_size & same_folder if same_size and same_folder else same_size or same_folder
		if len(found) != 1:
			return None, False
		return self.tracks[next(iter(found))], bool(same_size)
