from http.server import BaseHTTPRequestHandler, HTTPServer
import re
import threading
import unittest
from xml.sax.saxutils import escape

from src.media_server import MediaServer, MediaServerError

DESCRIPTION = """<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:ConnectionManager:1</serviceType><controlURL>/wrong</controlURL></service>
<service><serviceType>urn:schemas-upnp-org:service:ContentDirectory:1</serviceType><controlURL>/content</controlURL></service>
</serviceList></device></root>"""


class MediaServerTest(unittest.TestCase):
	"""Runs against a local server that answers like MediaMonkey"""

	def setUp(self):
		test = self
		self.songs, self.total, self.page_size, self.requests, self.truncated = [], None, 1000, [], False

		class Handler(BaseHTTPRequestHandler):
			def respond(self, text, status=200):
				self.send_response(status)
				self.end_headers()
				self.wfile.write(text.encode())

			def do_GET(self):
				self.respond(DESCRIPTION)

			def do_POST(self):
				body = self.rfile.read(int(self.headers['Content-Length'])).decode()
				test.requests.append((self.path, re.search('<ObjectID>(.*)</ObjectID>', body)[1]))
				if test.truncated:
					self.send_response(200)
					self.send_header('Content-Length', '1000')
					self.end_headers()
					return self.wfile.write(b'<s:Envelope')
				if test.songs is None:
					return self.respond('fault', 500)
				start = int(re.search(r'<StartingIndex>(\d+)', body)[1])
				# The extension contains a digit, like in 'ItemID=5.mp3'
				items = ''.join(
					'<container id="0\\Playlists\\child"/>' if song == 'child' else '<item id="0\\Playlists\\g\\ItemID={}.mp3"/>'.format(song)
					for song in test.songs[start:start + test.page_size])
				result = '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">{}</DIDL-Lite>'.format(items)
				self.respond('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><BrowseResponse><Result>{}</Result>'
					'<TotalMatches>{}</TotalMatches></BrowseResponse></s:Body></s:Envelope>'.format(
						escape(result), len(test.songs) if test.total is None else test.total))

			def log_message(self, *args):
				pass

		self.http = HTTPServer(('127.0.0.1', 0), Handler)
		threading.Thread(target=self.http.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
		self.addCleanup(self.http.server_close)
		self.addCleanup(self.http.shutdown)
		self.server = MediaServer(self.http.server_port)

	def test_reads_the_songs_in_order(self):
		self.songs = [5, 3, 40]
		self.assertEqual(self.server.read_playlist('g'), [5, 3, 40])
		self.assertEqual(self.requests, [('/content', '0\\Playlists\\g')])

	def test_reads_long_playlists_in_parts(self):
		self.songs, self.page_size = list(range(1, 8)), 3
		self.assertEqual(self.server.read_playlist('g'), self.songs)

	def test_an_empty_playlist_has_no_songs(self):
		self.assertEqual(self.server.read_playlist('g'), [])

	def test_an_incomplete_answer_is_an_error(self):
		# Otherwise the missing songs would be removed from Plex
		self.songs, self.total = [1, 2], 3
		with self.assertRaises(MediaServerError):
			self.server.read_playlist('g')

	def test_an_answer_that_breaks_off_is_an_error(self):
		self.truncated = True
		with self.assertRaises(MediaServerError):
			self.server.read_playlist('g')

	def test_child_playlists_are_not_songs(self):
		self.songs, self.page_size = ['child', 1, 2, 3, 'child'], 2
		self.assertEqual(self.server.read_playlist('g'), [1, 2, 3])
		self.assertEqual(len(self.requests), 3)

	def test_a_refused_request_is_an_error(self):
		self.songs = None
		with self.assertRaises(MediaServerError):
			self.server.read_playlist('g')

	def test_reports_that_the_server_is_not_running(self):
		self.http.shutdown()
		self.http.server_close()
		with self.assertRaises(ConnectionError):
			self.server.read_playlist('g')


if __name__ == '__main__':
	unittest.main()
