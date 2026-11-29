import json
import pathlib
import tempfile
import unittest
try:
    from contact_review import create
    from openpyxl import load_workbook
except ImportError:
    create = None


@unittest.skipIf(create is None, '선택 기능 requirements-review.txt 미설치')
class ContactReviewTests(unittest.TestCase):
    def test_review_keeps_numbers_literal_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as folder:
            root=pathlib.Path(folder); source=root/'source.json'; output=root/'review.xlsx'
            source.write_text(json.dumps({'contacts':[{'display_name':'=SUM(1,1)','rows':[
                {'mimetype':'vnd.android.cursor.item/phone_v2','data1':'01000000001'},
                {'mimetype':'vnd.android.cursor.item/phone_v2','data1':'01000000002'}]}]}),encoding='utf-8')
            self.assertEqual(create(source,output)['review_rows'],2)
            book=load_workbook(output)
            self.assertEqual(book['정리표']['C2'].value,'01000000001')
            self.assertEqual(book['정리표']['B2'].data_type,'s')
            self.assertEqual(book['정리표']['J2'].data_type,'f')
            with self.assertRaises(FileExistsError): create(source,output)

    def test_empty_contacts_produce_valid_workbook(self):
        with tempfile.TemporaryDirectory() as folder:
            root=pathlib.Path(folder); source=root/'source.json'
            source.write_text('{"contacts":[]}',encoding='utf-8')
            self.assertEqual(create(source,root/'empty.xlsx')['review_rows'],0)
