import unittest

from src.file_index import FileIndex
from src.MediaPlayer import MediaMonkey, PlexPlayer
from src.sync_items import AudioTag
from src.sync_pair import SyncState, TrackPair, normalize_album, normalize_title


class PlexTitle:
	def __init__(self, title):
		self.title = title


class PlexTrack:
	"""The parts of plexapi.audio.Track that matching reads"""

	def __init__(self, title, artist, album, index=1, original_title=None):
		self.title = title
		self.grandparentTitle = artist
		self.parentTitle = album
		self.originalTitle = original_title
		self.index = index
		self.userRating = None

	def artist(self):
		return PlexTitle(self.grandparentTitle)

	def album(self):
		return PlexTitle(self.parentTitle)


def tag(title, artist, album, track=1, track_artist=''):
	result = AudioTag(artist=artist, album=album, title=title)
	result.track = track
	result.track_artist = track_artist
	result.rating = 0.6
	return result


class TrackMatchingTest(unittest.TestCase):
	def match(self, source, *candidates):
		pair = TrackPair(MediaMonkey(), PlexPlayer(), source)
		self.score = pair.match(candidates=list(candidates))
		return pair

	def assertMatches(self, source, candidate):
		pair = self.match(source, candidate)
		self.assertIs(pair.destination, candidate)
		self.assertIs(pair.sync_state, SyncState.NEEDS_UPDATE)

	def assertRejected(self, source, candidate):
		pair = self.match(source, candidate)
		self.assertIsNone(pair.destination)
		self.assertIs(pair.sync_state, SyncState.ERROR)
		self.assertEqual(self.score, 0)

	def test_identical_track_scores_100(self):
		self.match(tag('Song', 'Artist', 'Album'), PlexTrack('Song', 'Artist', 'Album'))
		self.assertEqual(self.score, 100)

	def test_rejects_same_title_and_number_by_another_artist(self):
		self.assertRejected(tag('Intro', 'The xx', 'xx'), PlexTrack('Intro', 'Alt-J', 'An Awesome Wave'))

	def test_rejects_artists_who_only_share_a_surname(self):
		self.assertRejected(tag('Tum', 'Jagjit Singh', 'Marasim'), PlexTrack('Tum', 'Arijit Singh', 'Aashiqui'))

	def test_rejects_when_only_the_various_artists_placeholder_agrees(self):
		self.assertRejected(tag('Intro', 'Various Artists', 'Summer Hits'), PlexTrack('Intro', 'Various Artists', 'Piano Moods'))

	def test_rejects_when_only_missing_albums_agree(self):
		self.assertRejected(tag('Intro', 'The xx', ''), PlexTrack('Intro', 'Alt-J', '[Unknown Album]'))

	def test_accepts_track_artist_on_a_compilation(self):
		self.assertMatches(
			tag('Intro', 'The xx', 'xx', track=1),
			PlexTrack('Intro', 'Various Artists', 'Indie Mix', index=9, original_title='The xx'))

	def test_accepts_track_artist_of_a_plex_source(self):
		self.assertMatches(
			tag('Intro', 'Various Artists', 'Indie Mix', track=9, track_artist='The xx'),
			PlexTrack('Intro', 'The xx', 'xx', index=1))

	def test_accepts_one_of_several_artists(self):
		self.assertMatches(
			tag('Hum To Yun', 'Jagjit Singh; Chitra Singh', '', track=0),
			PlexTrack('Hum To Yun', 'Jagjit Singh', '5 CDs', index=4))

	def test_accepts_artist_in_different_case(self):
		self.assertMatches(
			tag('Breathless', 'SHANKAR MAHADEVAN', ''), PlexTrack('Breathless', 'Shankar Mahadevan', 'Gems', index=3))

	def test_accepts_agreeing_album_when_artist_is_missing(self):
		self.assertMatches(
			tag('Ez-Ez', '', 'Dhurandhar', track=2),
			PlexTrack('Ez-Ez', 'Various Artists', 'Dhurandhar (Original Motion Picture Soundtrack)', index=2))

	def test_accepts_identical_title_when_neither_side_has_artist_or_album(self):
		self.assertMatches(tag('Raag Todi (Trad.)', '', '', track=0), PlexTrack('Raag Todi (Trad.)', 'Various Artists', '', index=4))

	def test_rejects_different_title_when_neither_side_has_artist_or_album(self):
		self.assertRejected(tag('Raag Todi', '', '', track=4), PlexTrack('Raag Todi (Trad.)', 'Various Artists', '', index=4))

	def test_rejects_artist_whose_name_contains_the_other(self):
		self.assertRejected(tag('Intro', 'Prince', 'Purple Rain'), PlexTrack('Intro', 'Prince Royce', 'Phase II'))

	def test_rejects_album_whose_name_contains_the_other(self):
		self.assertRejected(tag('Intro', '', 'Hits'), PlexTrack('Intro', 'ABBA', 'Greatest Hits'))

	def test_rejects_different_artists_on_albums_with_the_same_name(self):
		self.assertRejected(
			tag('Intro', 'Queen', 'Greatest Hits', track=1), PlexTrack('Intro', 'ABBA', 'Greatest Hits', index=5))

	def test_accepts_differently_credited_artists_with_same_album_and_track_number(self):
		self.assertMatches(
			tag('Sun Zara', 'Sonu Nigam', 'Lucky', track=3), PlexTrack('Sun Zara', 'Adnan Sami', 'Lucky', index=3))

	def test_accepts_artists_that_differ_in_accents_punctuation_or_article(self):
		for source, candidate in (
				('Björk', 'Bjork'), ('A.R. Rahman', 'A R Rahman'), ('!!!', '!!!'), ('The Beatles', 'Beatles'),
				('Simon & Garfunkel', 'Simon and Garfunkel'), ('Rihanna feat. Jay-Z', 'Rihanna')):
			with self.subTest(source=source):
				self.assertMatches(tag('Song', source, 'One', track=1), PlexTrack('Song', candidate, 'Two', index=2))

	def test_accepts_soundtrack_suffix_without_matching_track_number(self):
		self.assertMatches(
			tag('Ez-Ez', '', 'Dhurandhar', track=0),
			PlexTrack('Ez-Ez', 'Various Artists', 'Dhurandhar (Original Motion Picture Soundtrack)', index=2))

	def test_prefers_the_exact_album_edition(self):
		deluxe = PlexTrack('Song', 'Artist', 'Album (Deluxe)')
		standard = PlexTrack('Song', 'Artist', 'Album')
		for candidates in ((deluxe, standard), (standard, deluxe)):
			self.assertIs(self.match(tag('Song', 'Artist', 'Album'), *candidates).destination, standard)

	def test_rejects_longer_title_by_the_same_artist_on_the_same_album(self):
		self.assertRejected(tag('Love', 'Artist', 'Album', track=1), PlexTrack('Love Story', 'Artist', 'Album', index=5))

	def test_rejects_another_version_of_the_song(self):
		for version in ('Guncha (Unplugged)', 'Guncha [Remix]', 'Guncha - Live', 'Guncha (Part 2)', 'Guncha (Female)'):
			with self.subTest(version=version):
				self.assertRejected(tag('Guncha', 'Artist', 'Album'), PlexTrack(version, 'Artist', 'Album'))

	def test_accepts_titles_that_differ_only_in_credits_or_punctuation(self):
		for title in ('Mehbooba (From "Sholay")', 'Mehbooba [feat. Someone Else]', 'mehbooba!', 'Mehbooba (Original Motion Picture Soundtrack)'):
			with self.subTest(title=title):
				self.assertMatches(tag('Mehbooba', 'Artist', 'One', track=1), PlexTrack(title, 'Artist', 'Two', index=2))

	def test_rejects_another_version_named_inside_a_credit(self):
		for version in (
				'Guncha (feat. X Remix)', 'Guncha (From "Film" - Reprise)', 'Guncha [ft. DJ Y - Live]',
				'Guncha feat. X (Remix)', 'Guncha (From the Vault)'):
			with self.subTest(version=version):
				self.assertRejected(tag('Guncha', 'Artist', 'Album'), PlexTrack(version, 'Artist', 'Album'))

	def test_accepts_other_spellings_of_the_same_title(self):
		for source, candidate in (
				('Song', 'Song - From "Film"'), ('Song', 'Song feat. X'), ('Song', 'Song\uff08From "Film"\uff09'),
				('Song', 'Song (From "Dil (The Heart) Se")'), ('Rock & Roll', 'Rock and Roll'),
				("Don't Stop", 'Dont Stop'), ("Don't Stop", 'Don\u2019t Stop'), ('D\u00e9j\u00e0 Vu', 'Deja Vu')):
			with self.subTest(source=source, candidate=candidate):
				self.assertMatches(tag(source, 'Artist', 'Album'), PlexTrack(candidate, 'Artist', 'Album'))

	def test_rejects_different_words(self):
		# The Cyrillic words differ only in a letter that Unicode can write as a base letter plus a mark
		for source, candidate in (('\u041c\u043e\u0439', '\u041c\u043e\u0438'), ('End', 'The End')):
			with self.subTest(source=source):
				self.assertRejected(tag(source, 'Artist', 'Album'), PlexTrack(candidate, 'Artist', 'Album'))

	def test_prefers_the_exact_title(self):
		credited = PlexTrack('Mehbooba (From "Sholay")', 'Artist', 'Album')
		exact = PlexTrack('Mehbooba', 'Artist', 'Album')
		for candidates in ((credited, exact), (exact, credited)):
			self.assertIs(self.match(tag('Mehbooba', 'Artist', 'Album'), *candidates).destination, exact)

	def test_rejects_a_score_below_the_minimum(self):
		# The artists agree, but are not identical, and nothing else supports the match
		self.assertRejected(tag('Song', 'Suresh Wadekar', 'One', track=1), PlexTrack('Song', 'Suresh Wadkar', 'Two', index=2))

	def test_untitled_track_is_skipped(self):
		pair = TrackPair(MediaMonkey(), PlexPlayer(), tag('', 'Artist', 'Album'))
		self.assertEqual(pair.match(), 0)
		self.assertIs(pair.sync_state, SyncState.ERROR)

	def test_words_that_look_like_a_credit_belong_to_the_title(self):
		for title, other in (
				('6 Ft. Under', '6 Ft. Deep'), ('A Great Feat', 'A Great'), ('Letter - From Me', 'Letter - From You')):
			with self.subTest(title=title):
				self.assertNotEqual(normalize_title(title), normalize_title(other))
		for title in ('Song ft. X', 'Song - feat. X', 'Song featuring X', 'Song - From "Film"', 'Song - From \u201cFilm\u201d'):
			with self.subTest(title=title):
				self.assertEqual(normalize_title(title), 'song')

	def test_volumes_in_brackets_are_different_albums(self):
		self.assertNotEqual(normalize_album('Love Songs (Vol. 1)'), normalize_album('Love Songs (Vol. 2)'))
		self.assertNotEqual(normalize_album('Love Songs [Part 1]'), normalize_album('Love Songs [Part 2]'))
		self.assertEqual(normalize_album('Love Songs (Vol. 1)'), normalize_album('Love Songs, Vol. 1'))
		self.assertEqual(normalize_album('Love Songs (Deluxe) [2009 Remaster]'), 'love songs')

	def test_rejects_another_volume_of_a_numbered_compilation(self):
		self.assertRejected(
			tag('Intro', '', 'Now Thats What I Call Music 45'),
			PlexTrack('Intro', 'Various Artists', 'Now Thats What I Call Music 46'))

	def test_accepts_longer_artist_name_on_the_same_album_without_track_number(self):
		self.assertMatches(
			tag('Jewel', 'Nusrat Fateh Ali Khan', 'Star Crazy', track=0),
			PlexTrack('Jewel', 'Ustad Nusrat Fateh Ali Khan', 'Star Crazy', index=2))

	def test_accepts_longer_name_of_one_of_several_artists_on_the_same_album(self):
		self.assertMatches(
			tag('Bhagat Singh', 'Honey Singh; Diljeet Dosanjh', 'Singles', track=0),
			PlexTrack('Bhagat Singh', 'Yo Yo Honey Singh', 'Singles', index=2))

	def test_falls_back_to_the_candidate_that_agrees(self):
		# The wrong artist's track outscores the right one on track number and album spelling
		wrong = PlexTrack('Intro', 'The yy', 'Live at Rome', index=1)
		right = PlexTrack('Intro', 'Various Artists', 'Indie Mix', index=9, original_title='The xx')
		pair = self.match(tag('Intro', 'The xx', 'Live at Reading', track=1), wrong, right)
		self.assertIs(pair.destination, right)


class FileMatchingTest(unittest.TestCase):
	def match(self, source, by_file, by_title=()):
		"""Matches a source stored as Song.mp3, when Plex has by_file for that file and finds by_title by title"""
		source.file_path, source.file_size = 'C:\\m\\Song.mp3', 10
		player = PlexPlayer()
		self.searches = []

		def search_tracks(key, value):
			self.searches.append(value)
			return list(by_title)
		player.search_tracks = search_tracks
		pair = TrackPair(MediaMonkey(), player, source, FileIndex([(by_file, [('/data/Song.mp3', 10)])]))
		self.score = pair.match()
		return pair

	def test_file_wins_over_better_tags(self):
		same_file = PlexTrack('Song', 'Artist', 'Other', index=9)
		same_tags = PlexTrack('Song', 'Artist', 'Album', index=1)
		pair = self.match(tag('Song', 'Artist', 'Album'), same_file, [same_tags])
		self.assertIs(pair.destination, same_file)
		self.assertIs(pair.sync_state, SyncState.NEEDS_UPDATE)
		self.assertEqual((self.score, self.searches), (100, []))

	def test_file_matches_without_usable_artist_and_album(self):
		candidate = PlexTrack('Song', 'Wrong Artist', 'Wrong Album')
		self.assertIs(self.match(tag('Song', '', ''), candidate).destination, candidate)

	def test_file_matches_when_a_title_is_missing(self):
		for source, candidate in (('', 'Song'), ('Song', ''), ('Song', None)):
			with self.subTest(source=source, candidate=candidate):
				track = PlexTrack(candidate, 'Artist', 'Album')
				self.assertIs(self.match(tag(source, 'Artist', 'Album'), track).destination, track)

	def test_falls_back_to_tags_when_the_file_has_another_title(self):
		same_tags = PlexTrack('Song', 'Artist', 'Album')
		pair = self.match(tag('Song', 'Artist', 'Album'), PlexTrack('Unrelated', 'Artist', 'Album'), [same_tags])
		self.assertIs(pair.destination, same_tags)

	def test_falls_back_to_tags_when_the_file_is_unknown(self):
		same_tags = PlexTrack('Song', 'Artist', 'Album')
		player = PlexPlayer()
		player.search_tracks = lambda key, value: [same_tags]
		pair = TrackPair(MediaMonkey(), player, tag('Song', 'Artist', 'Album'), FileIndex([]))
		pair.match()
		self.assertIs(pair.destination, same_tags)


class ChangedFileMatchingTest(unittest.TestCase):
	"""Folder and file name are the same, but not the size"""

	def match(self, source, candidate):
		source.file_path, source.file_size = 'C:\\m\\Greatest Hits\\01 Intro.mp3', 100
		player = PlexPlayer()
		player.search_tracks = lambda key, value: []
		index = FileIndex([(candidate, [('/data/Greatest Hits/01 Intro.mp3', 200)])])
		pair = TrackPair(MediaMonkey(), player, source, index)
		pair.match()
		return pair

	def test_accepts_the_same_artist(self):
		candidate = PlexTrack('Intro', 'The xx', 'Other')
		self.assertIs(self.match(tag('Intro', 'The xx', 'Greatest Hits'), candidate).destination, candidate)

	def test_rejects_another_artist(self):
		self.assertIsNone(self.match(tag('Intro', 'Alt-J', 'One'), PlexTrack('Intro', 'The xx', 'Two')).destination)

	def test_rejects_a_missing_title(self):
		self.assertIsNone(self.match(tag('', 'Artist', 'Album'), PlexTrack('Hotel California', 'Artist', 'Album')).destination)


class ReverseFileMatchingTest(unittest.TestCase):
	def test_any_file_of_a_plex_track_identifies_the_mediamonkey_track(self):
		source = tag('Song', 'Artist', 'Album')
		source.file_path, source.file_size, source.other_files = '/data/Song.flac', 20, [('/data/Song.mp3', 10)]
		destination = tag('Song', '', '')
		index = FileIndex([(destination, [('C:\\m\\Song.mp3', 10)])])
		pair = TrackPair(PlexPlayer(), MediaMonkey(), source, index)
		pair.match()
		self.assertIs(pair.destination, destination)


class NameSimilarityTest(unittest.TestCase):
	def match(self, source_artist, candidate_artist):
		player = PlexPlayer()
		player.search_tracks = lambda key, value: [PlexTrack('Song', candidate_artist, 'Zed')]
		pair = TrackPair(MediaMonkey(), player, tag('Song', source_artist, 'Alpha'))
		pair.match()
		return pair.destination is not None

	def test_rounds_the_similarity_before_comparing_it(self):
		self.assertTrue(self.match('Sadhana Sargam', 'Sadhona Sargamy'))  # 89.7

	def test_scattered_common_letters_do_not_make_names_similar(self):
		self.assertFalse(self.match('Hariharan Subramaniam', 'Haiiharin Subramaniam'))


if __name__ == '__main__':
	unittest.main()
