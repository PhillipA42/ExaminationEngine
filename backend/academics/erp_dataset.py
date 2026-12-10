"""Shared catalogue and synthetic-data helpers for Kisii ERP development data."""
import hashlib
import json
import re
from pathlib import Path


CATALOGUE_PATH = Path(__file__).resolve().parent / 'data' / 'kisii_catalogue.json'


def load_catalogue():
    with CATALOGUE_PATH.open(encoding='utf-8') as source:
        return json.load(source)


def stable_id(kind, *parts):
    value = '|'.join(str(part).strip() for part in parts)
    digest = hashlib.sha256(value.encode('utf-8')).hexdigest()[:20].upper()
    return f'SYN-{kind}-{digest}'


def catalogue_programmes(catalogue):
    for school in catalogue['schools']:
        for department in school['departments']:
            for programme in department['programmes']:
                yield school, department, programme, 'MAPPED'
        for programme in school['school_programmes']:
            yield school, None, programme, programme.get('department_mapping_status', 'PENDING_VERIFICATION')


def qualification_level(name):
    value = name.lower().strip()
    if value.startswith('certificate'):
        return 'CERTIFICATE'
    if value.startswith('diploma in') or value.startswith('diploma of') or value.startswith('diploma '):
        return 'DIPLOMA'
    if value.startswith('post graduate diploma') or value.startswith('postgraduate diploma'):
        return 'POSTGRADUATE_DIPLOMA'
    if value.startswith('phd') or value.startswith('ph.d') or value.startswith('doctor'):
        return 'DOCTORATE'
    if value.startswith('msc') or value.startswith('ma ') or value.startswith('mba') or value.startswith('mhrm') or value.startswith('master') or value.startswith('med '):
        return 'MASTERS'
    return 'UNDERGRADUATE_DEGREE'


def programme_duration(level):
    # These estimates are synthetic defaults, not institutional duration rules.
    return {
        'CERTIFICATE': 1,
        'DIPLOMA': 2,
        'POSTGRADUATE_DIPLOMA': 1,
        'UNDERGRADUATE_DEGREE': 4,
        'MASTERS': 2,
        'DOCTORATE': 3,
    }[level]


def legacy_course_level(level):
    if level in {'DOCTORATE', 'MASTERS', 'POSTGRADUATE_DIPLOMA'}:
        return 'POSTGRADUATE'
    if level in {'CERTIFICATE', 'DIPLOMA'}:
        return 'DIPLOMA'
    return 'UNDERGRADUATE'


def programme_subject(name):
    """Produce a readable subject stem for clearly synthetic unit titles."""
    value = re.sub(r'^BSc in |^BA in |^BEd in |^BEd |^PhD in |^MSc in |^MA in |^MBA ?|^MHRM ?|^Master of |^Bachelor of ', '', name, flags=re.I)
    value = re.sub(r'^Diploma in |^Certificate in |^Post Graduate Diploma in ', '', value, flags=re.I)
    value = re.sub(r'\s*\([^)]*\)\s*$', '', value).strip(' —-')
    return value or name


def unit_titles(programme_name, qualification, year, semester):
    subject = programme_subject(programme_name)
    if qualification == 'DOCTORATE' and year == programme_duration(qualification):
        titles = [
            f'Dissertation Research in {subject}',
            f'Thesis Seminar in {subject}',
            f'Advanced Research Methods in {subject}',
            f'Research Colloquium in {subject}',
            f'Doctoral Thesis in {subject}',
        ]
    else:
        phase = {
            1: ('Foundations', 'Principles', 'Methods', 'Applications', 'Seminar'),
            2: ('Theory', 'Analysis', 'Research Methods', 'Applied Practice', 'Elective Seminar'),
            3: ('Advanced Studies', 'Professional Practice', 'Research Design', 'Special Topics', 'Project Seminar'),
            4: ('Current Issues', 'Integrated Practice', 'Research Project', 'Capstone Studies', 'Elective Seminar'),
        }.get(year, ('Foundations', 'Methods', 'Applications', 'Research', 'Seminar'))
        semester_focus = 'I' if semester == 1 else 'II'
        titles = [f'{phase[index]} in {subject} ({semester_focus})' for index in range(5)]
    if qualification in {'MASTERS', 'DOCTORATE', 'POSTGRADUATE_DIPLOMA'}:
        titles[-2] = f'Graduate Research Methods in {subject} (Semester {semester})'
        titles[-1] = f'{"Thesis" if qualification == "DOCTORATE" else "Project"} Seminar in {subject} (Semester {semester})'
    return titles
