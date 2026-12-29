import unittest

from src.file_index import FileIndex


class FileIndexTest(unittest.TestCase):
	def find(self, files, path, size):
		"""Indexes one track per (path, size) and returns the position of the track that was found"""
		return FileIndex((position, [file]) for position, file in enumerate(files)).find(path, size)[0]

	def test_finds_same_name_and_size_across_path_styles(self):
		files = [('/data/Music/Pop/other.mp3', 10), ('/data/Music/Pop/Song.mp3', 10)]
		self.assertEqual(self.find(files, ':\\Library\\Moved\\song.MP3', 10), 1)

	def test_folder_decides_between_identical_copies(self):
		files = [('/m/One/song.mp3', 10), ('/m/Two/song.mp3', 10)]
		self.assertEqual(self.find(files, 'C:\\m\\Two\\song.mp3', 10), 1)

	def test_folder_and_name_are_enough_when_the_size_changed(self):
		self.assertEqual(self.find([('/m/One/song.mp3', 10)], 'C:\\m\\One\\song.mp3', 12), 0)

	def test_name_alone_is_not_enough(self):
		self.assertIsNone(self.find([('/m/One/song.mp3', 10)], 'C:\\m\\Two\\song.mp3', 12))

	def test_does_not_guess_between_equal_candidates(self):
		files = [('/a/One/song.mp3', 10), ('/b/One/song.mp3', 10)]
		self.assertIsNone(self.find(files, 'C:\\m\\One\\song.mp3', 10))

	def test_unknown_sizes_do_not_match_each_other(self):
		self.assertIsNone(self.find([('/m/One/song.mp3', None)], 'C:\\m\\Two\\song.mp3', None))

	def test_missing_path_finds_nothing(self):
		for path in (None, ''):
			self.assertIsNone(self.find([('/m/One/song.mp3', 10), ('', 5)], path, 5))

	def test_composed_and_decomposed_accents_are_the_same_name(self):
		self.assertEqual(self.find([('/m/One/De\u0301ja\u0300.mp3', 10)], 'C:\\x\\D\u00e9j\u00e0.mp3', 10), 0)

	def test_track_with_two_identical_files_is_one_track(self):
		index = FileIndex([('track', [('/m/One/song.mp3', 10), ('/m/Two/song.mp3', 10)])])
		self.assertEqual(index.find('C:\\x\\song.mp3', 10), ('track', True))

	def test_tells_whether_the_size_confirms_the_match(self):
		index = FileIndex([('track', [('/m/One/song.mp3', 10)])])
		self.assertEqual(index.find('C:\\m\\One\\song.mp3', 10), ('track', True))
		self.assertEqual(index.find('C:\\m\\One\\song.mp3', 12), ('track', False))

	def test_does_not_guess_when_size_and_folder_point_to_different_files(self):
		self.assertIsNone(self.find([('/m/One/song.mp3', 11), ('/m/Two/song.mp3', 10)], 'C:\\m\\One\\song.mp3', 10))

	def test_does_not_guess_when_none_of_several_equal_files_is_in_the_folder(self):
		files = [('/m/One/song.mp3', 11), ('/m/Two/song.mp3', 10), ('/m/Three/song.mp3', 10)]
		self.assertIsNone(self.find(files, 'C:\\m\\One\\song.mp3', 10))


if __name__ == '__main__':
	unittest.main()
