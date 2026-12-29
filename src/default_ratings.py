import json
import math
import os


class DefaultRatings:
	"""
	Remembers which Plex tracks got a rating only because of --include-unrated.
	Plex itself can not tell these ratings from those chosen by the user.
	"""

	def __init__(self, path, server):
		"""
		:param path: JSON file with the normalized ratings by server and track key. It is created when needed.
		:param server: name of the Plex server, because track keys are only unique within a server
		"""
		self.path = path
		self.server = server.casefold()
		self._ratings = None  # of this server, read on first use

	def _read(self):
		if not os.path.exists(self.path):
			return {}
		with open(self.path, encoding='utf-8') as file:
			return json.load(file)

	def includes(self, key, rating):
		"""Whether the track still has the default rating it was given"""
		if self._ratings is None:
			self._ratings = self._read().get(self.server, {})
		default = self._ratings.get(key)
		return default is not None and math.isclose(default, rating)

	def add(self, ratings):
		"""
		:param ratings: normalized ratings by track key
		"""
		if not ratings:
			return
		content = self._read()
		content.setdefault(self.server, {}).update(ratings)
		# Replace the file at once, so that an interruption does not damage it
		temporary_path = self.path + '.tmp'
		with open(temporary_path, 'w', encoding='utf-8') as file:
			json.dump(content, file, indent=1)
		os.replace(temporary_path, self.path)
		self._ratings = content[self.server]
