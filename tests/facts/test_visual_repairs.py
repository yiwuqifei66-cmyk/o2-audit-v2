"""Synthetic regressions: layout, identities and formats independent of public IDs."""
import cv2
import numpy as np
import pytest

from o2audit_v2.annotate.runner import locate_target
from o2audit_v2.extract.geometry import detect_visual_geometry
from o2audit_v2.extract.matrix import detect_component_matrix
from o2audit_v2.facts.builder import _assign_lines_to_panels, _merge_line_fragments, _parse_fields, _apply_occlusions


def line(text, box):
    return {'text': text, 'bbox': box, 'status': 'value', 'score': 1.0, 'line_id': text}


def test_fragments_preserve_units_and_separate_fields_and_rows():
    lines = [line('标称重量：420', [.1, .2, .3, .24]),
             line('g', [.299, .21, .32, .24]),
             line('型号：LAMP-9', [.34, .2, .5, .24]),
             line('kg', [.30, .3, .34, .34])]
    result = _merge_line_fragments(lines)
    assert [item['text'] for item in result] == ['标称重量：420 g', '型号：LAMP-9', 'kg']


@pytest.mark.parametrize('scale', [1, 2])
def test_nested_frames_assign_fields_to_distinct_labels(scale):
    image = np.full((400 * scale, 600 * scale, 3), 255, np.uint8)
    for box in [(20, 30, 580, 360), (60, 70, 450, 130), (60, 150, 450, 210)]:
        x1, y1, x2, y2 = [n * scale for n in box]
        cv2.rectangle(image, (x1, y1), (x2, y2), (40, 40, 40), 2 * scale)
    lines = [line('型号：LAMP-9', [.12, .22, .35, .27]),
             line('材料编号：QLAB-123456', [.12, .42, .55, .47])]
    geo = detect_visual_geometry(image, lines, 'label')
    _assign_lines_to_panels(lines, geo['panels'])
    assert lines[0]['panel_id'] != lines[1]['panel_id']
    assert geo['occlusions'] == []


def test_gray_patch_binds_to_unreadable_label_and_annotation_union():
    image = np.full((400, 600, 3), 255, np.uint8)
    cv2.rectangle(image, (30, 60), (550, 180), (40, 40, 40), 2)
    cv2.rectangle(image, (150, 85), (240, 110), (150, 150, 150), -1)
    lines = [line('型号：', [.1, .21, .24, .28])]
    geo = detect_visual_geometry(image, lines, 'label')
    _assign_lines_to_panels(lines, geo['panels'])
    _parse_fields(geo['panels'], lines)
    _apply_occlusions(geo['panels'], geo['occlusions'])
    assert any(item['covers_field'] == '型号' for item in geo['occlusions'])
    value, status, box = locate_target(geo, '型号完整行', {})
    assert value is None and status == 'unreadable'
    assert box[2] >= .4


@pytest.mark.parametrize('scale', [1, 2])
def test_matrix_keeps_shuffled_header_identities_and_cell_states(scale):
    image = np.full((500, 650, 3), 255, np.uint8)
    for x in [150, 350, 550]:
        cv2.line(image, (x, 150), (x, 450), (100, 100, 100), 2)
    for y in [150, 300, 450]:
        cv2.line(image, (150, y), (550, y), (100, 100, 100), 2)
    cv2.circle(image, (450, 225), 10, (20, 20, 20), -1)
    cv2.rectangle(image, (155, 305), (345, 445), (180, 180, 180), -1)
    lines = [line('Z8', [220/650, .22, 280/650, .26]),
             line('K2', [420/650, .22, 480/650, .26]),
             line('part-b', [.1, .42, .2, .48]),
             line('part-a', [.1, .72, .2, .78])]
    image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    grid = detect_component_matrix(image, lines, [])
    assert grid['row_ids'] == ['part-b', 'part-a']
    assert grid['col_ids'] == ['Z8', 'K2']
    assert [cell['state'] for cell in grid['cells']] == ['absent', 'present', 'unreadable', 'absent']
    assert detect_component_matrix(image, lines[:-1], []) is None


def test_triangle_has_one_solid_dot_and_outline_is_deduplicated():
    image = np.full((600, 600, 3), 255, np.uint8)
    polygon = np.array([[300, 150], [200, 320], [400, 320]])
    cv2.polylines(image, [polygon], True, (20, 20, 20), 4)
    cv2.circle(image, (300, 265), 10, (20, 20, 20), -1)
    cv2.circle(image, (390, 170), 10, (20, 20, 20), -1)  # in bbox, outside triangle
    marks = detect_visual_geometry(image, [])['marks']
    assert len([mark for mark in marks if mark['shape'] == 'triangle']) == 1
    assert len([mark for mark in marks if mark['shape'] == 'dot']) == 1


def test_separate_tag_requires_a_visible_bridge_between_frames():
    image = np.full((500, 700, 3), 255, np.uint8)
    cv2.rectangle(image, (40, 40), (250, 440), (30, 30, 30), 2)
    cv2.rectangle(image, (350, 140), (630, 220), (30, 30, 30), 2)
    cv2.line(image, (250, 150), (350, 170), (30, 30, 30), 3)
    geo = detect_visual_geometry(image, [])
    tags = [panel for panel in geo['panels'] if panel['carrier']['type'] == 'tag']
    assert any(panel['bbox'][0] > .45 and panel['carrier']['connection_visible'] for panel in tags)


@pytest.mark.parametrize('name,value,status', [
    ('材料编号', 'QLAB-123456', 'value'), ('材料编号', 'QLAB-12345', 'invalid_value'),
    ('生产日期', '2032-02-29', 'value'), ('生产日期', '2031-02-29', 'invalid_value')])
def test_annotation_format_validation(name, value, status):
    field = {'name': name, 'value': value, 'status': 'value', 'raw': f'{name}：{value}',
             'bbox': [.1, .2, .5, .3]}
    extracted, actual, _ = locate_target({'panels': [{'fields': [field]}]}, name, {})
    assert extracted == field['raw']
    assert actual == status
