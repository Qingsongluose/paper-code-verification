"""HTTP boundaries for the local catalog UI, without Docker or model calls."""
import json
from http.server import ThreadingHTTPServer
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from runtime_tests.ui import server


class QuietHandler(server.DashboardHandler):
    def log_message(self,*args): pass


class CatalogHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),QuietHandler)
        cls.base=f'http://127.0.0.1:{cls.http.server_address[1]}'
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()

    def request(self,path,body=None,token=True,origin='http://127.0.0.1:8765'):
        headers={'Host':'127.0.0.1:8765','Origin':origin,'Content-Type':'application/json'}
        if token: headers['X-Review-Token']=server.SESSION_TOKEN
        request=Request(self.base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with urlopen(request,timeout=5) as response: return response.status,json.load(response)
        except HTTPError as error: return error.code,json.load(error)

    def test_missing_session_token_blocks_creation(self):
        with patch.object(server.catalog_web,'start') as create:
            code,_=self.request('/api/catalog/create',{'candidate':'liblinear'},token=False)
        self.assertEqual(code,403);create.assert_not_called()

    def test_foreign_origin_blocks_creation(self):
        with patch.object(server.catalog_web,'start') as create:
            code,_=self.request('/api/catalog/create',{'candidate':'liblinear'},origin='https://other.example')
        self.assertEqual(code,403);create.assert_not_called()

    def test_valid_submission_reaches_catalog_controller(self):
        with patch.object(server.catalog_web,'start',return_value={'task_id':'PCV-WEB-12345678'}) as create:
            code,body=self.request('/api/catalog/create',{'candidate':'GloVe','mode':'saved'})
        self.assertEqual(code,202);create.assert_called_once_with('GloVe','saved',None)
        self.assertEqual(body['task_id'],'PCV-WEB-12345678')

    def test_bad_approval_is_rejected(self):
        with patch.object(server.catalog_web,'decide',side_effect=ValueError('Review the current plan')):
            code,_=self.request('/api/catalog/PCV-WEB-12345678/decision',dict(plan_hash='stale',reviewer='Test',note='Test',approve=True))
        self.assertEqual(code,400)

    def test_incomplete_report_cannot_be_downloaded(self):
        with patch.object(server.catalog_web,'view',return_value={'state':'awaiting_review'}):
            code,_=self.request('/api/catalog/PCV-WEB-12345678/report')
        self.assertEqual(code,400)

    def test_unknown_artifact_is_rejected(self):
        with patch.object(server.catalog_web,'artifact',side_effect=ValueError('Choose a recorded output')):
            code,_=self.request('/api/catalog/PCV-WEB-12345678/artifact/unknown.txt')
        self.assertEqual(code,400)


if __name__=='__main__': unittest.main()
