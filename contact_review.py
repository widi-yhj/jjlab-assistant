"""연락처 중복·여러 번호를 검토하는 XLSX. 표시만 하며 휴대폰을 수정하지 않는다."""
import argparse
import json
import pathlib
from collections import Counter
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from contacts import number, PREFIX


def create(source, output):
    contacts = []
    for i, item in enumerate(json.loads(source.read_text(encoding='utf-8-sig'))['contacts'], 1):
        phones = sorted({number(row.get('data1')) for row in item['rows'] if row['mimetype'] == PREFIX+'phone_v2' and row.get('data1')})
        contacts.append((f'C{i:05}', item.get('display_name', ''), phones))
    names = Counter(name for _, name, _ in contacts if name)
    phones = Counter(phone for _, _, values in contacts for phone in values)
    workbook = Workbook()
    review = workbook.active; review.title = '정리표'
    review.append(['연락처번호','저장 이름','번호','확인할 점','처리','적용 대상','수정 이름','수정 번호','메모','상태'])
    all_rows = workbook.create_sheet('전체 연락처')
    all_rows.append(['연락처번호','저장 이름','전체 번호','확인할 점'])
    literal = lambda value: "'"+value if value.startswith(('=', '+', '-', '@')) else value
    for contact_id, name, values in contacts:
        reasons = (['같은 이름'] if names[name] > 1 else []) + (['여러 번호'] if len(values) > 1 else []) + (['같은 번호'] if any(phones[p] > 1 for p in values) else [])
        all_rows.append([contact_id,literal(name), ', '.join(values), ' · '.join(reasons)])
        if reasons:
            for phone in values or ['']:
                row = review.max_row+1
                review.append([contact_id,literal(name),phone,' · '.join(reasons),'보류','선택한 폰','','','',f'=IF(AND(E{row}="수정/저장",G{row}="",H{row}=""),"수정 내용 필요",IF(OR(E{row}="보류",E{row}=""),"미표시","표시됨"))'])
    validation = DataValidation(type='list', formula1='"보류,유지,번호 삭제,연락처 삭제,수정/저장"')
    review.add_data_validation(validation)
    if review.max_row > 1: validation.add(f'E2:E{review.max_row}')
    for sheet in workbook:
        sheet.freeze_panes = 'C2'; sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.fill = PatternFill('solid', fgColor='1F3D5B'); cell.font = Font(color='FFFFFF',bold=True)
        for column in sheet.columns:
            sheet.column_dimensions[column[0].column_letter].width = 25
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if cell.data_type != 'f': cell.number_format = '@'
    if output.exists(): raise FileExistsError('기존 검토표를 덮어쓰지 않습니다.')
    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output)
    check = load_workbook(output)
    if check['전체 연락처'].max_row != len(contacts)+1: raise RuntimeError('저장 결과 행 수 불일치')
    return {'contacts':len(contacts),'review_rows':review.max_row-1,'phone_changed':False}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=pathlib.Path); parser.add_argument('output', type=pathlib.Path)
    args=parser.parse_args(); print(json.dumps(create(args.source,args.output)))
