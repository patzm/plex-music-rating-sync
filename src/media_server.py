from html import escape
from http.client import HTTPException
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import ProxyHandler, Request, build_opener
from xml.etree import ElementTree


class MediaServerError(Exception):
	"""The media server gave an answer that can not be used"""


class MediaServer:
	"""
	Reads playlists from the UPnP/DLNA media server of the MediaMonkey instance running on this computer.
	The database only contains the rules of automatic playlists. MediaMonkey evaluates them when a client asks.
	"""
	service = 'urn:schemas-upnp-org:service:ContentDirectory:1'
	timeout = 60  # seconds
	page_size = 500

	def __init__(self, port):
		self.url = 'http://127.0.0.1:{}/DeviceDescription.xml'.format(port)
		self.control_url = None
		self.opener = build_opener(ProxyHandler({}))  # a proxy can not reach this computer

	def _request(self, request):
		"""
		:raises MediaServerError: if the answer is an error or not XML
		:raises OSError: if there is no connection
		"""
		try:
			with self.opener.open(request, timeout=self.timeout) as response:
				return ElementTree.fromstring(response.read())
		except HTTPError as e:
			raise MediaServerError(str(e)) from e
		except URLError as e:
			raise ConnectionError(str(e.reason)) from e
		except (HTTPException, ElementTree.ParseError) as e:  # for example if the answer breaks off
			raise MediaServerError('invalid answer: {!r}'.format(e)) from e

	@staticmethod
	def _text(element, name):
		"""Text of the first descendant with this name in any namespace"""
		return next((child.text or '' for child in element.iter() if child.tag.split('}')[-1] == name), None)

	def _find_control_url(self):
		for service in self._request(self.url).iter():
			if service.tag.split('}')[-1] == 'service' and self._text(service, 'serviceType') == self.service:
				return urljoin(self.url, self._text(service, 'controlURL'))
		raise MediaServerError('the server does not share any content')

	def _browse(self, object_id, start):
		"""
		:return: (IDs of the children from this position on, None for those that are not songs; total number of children)
		"""
		body = (
			'<?xml version="1.0" encoding="utf-8"?>'
			'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
			'<s:Body><u:Browse xmlns:u="{}"><ObjectID>{}</ObjectID><BrowseFlag>BrowseDirectChildren</BrowseFlag><Filter>*</Filter>'
			'<StartingIndex>{}</StartingIndex><RequestedCount>{}</RequestedCount><SortCriteria></SortCriteria></u:Browse></s:Body></s:Envelope>'
		).format(self.service, escape(object_id), start, self.page_size)
		answer = self._request(Request(self.control_url, body.encode('utf-8'), {
			'Content-Type': 'text/xml; charset="utf-8"', 'SOAPAction': '"{}#Browse"'.format(self.service)}))
		try:
			result = ElementTree.fromstring(self._text(answer, 'Result'))
			return [child.get('id', '') if child.tag.split('}')[-1] == 'item' else None for child in result], int(self._text(answer, 'TotalMatches'))
		except (TypeError, ValueError, ElementTree.ParseError) as e:
			raise MediaServerError('invalid answer: {}'.format(e)) from e

	def read_playlist(self, guid):
		"""
		:param guid: GUID of the playlist in the database
		:return: database IDs of all songs in the playlist, in order
		"""
		if self.control_url is None:
			self.control_url = self._find_control_url()
		songs, position = [], 0
		while True:
			children, total = self._browse('0\\Playlists\\' + guid, position)
			position += len(children)
			for item in children:
				if item is None:  # a child playlist
					continue
				song = re.search(r'ItemID=(\d+)', item)
				if song is None:
					raise MediaServerError('unknown item {}'.format(item))
				songs.append(int(song.group(1)))
			if position >= total:
				return songs
			if not children:
				raise MediaServerError('only {} of {} songs were received'.format(position, total))
