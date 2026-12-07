"""Generic relation checks using arbitrary identities and values."""
import unittest

from o2audit_v2.engine.ops import chk_component_pairs
from o2audit_v2.engine.visual_ops import chk_occlusion_supplement


def field(name, value):
    return {'name': name, 'value': value, 'status': 'value' if value else 'unreadable',
            'bbox': [.1, .2, .4, .3] if name == '型号' else [.1, .4, .5, .5]}


def page(identity, model, number):
    return {'material_id': identity, 'inferred_kind': 'package',
            'panels': [{'fields': [field('型号', model), field('材料编号', number)]}],
            'occlusions': [] if model else [{'bbox': [.2, .2, .4, .3], 'covers_field': '型号'}]}


class SupplementAnchorsTest(unittest.TestCase):
    def test_shared_business_anchors(self):
        original = page('photo-one', None, 'QLAB-112233')
        for number, expected in [('QLAB-112233', True), ('QLAB-998877', False), (None, None)]:
            with self.subTest(number=number):
                supplement = page('photo-two', 'LAMP-8', number)
                result = chk_occlusion_supplement({}, {'declared': {'target_field': '型号'},
                                                      'pages': [original, supplement]})
                self.assertIs(result.ok, expected)


class ComponentPairsTest(unittest.TestCase):
    def context(self, texts=(), cells=()):
        return {'declared': {'declared_components': [{'component_id': 'arm', 'model': 'PART-92'},
                                                    {'component_id': 'base', 'model': 'PART-31'}]},
                'documents': [{'_material_id': 'document', '_page_index': 1, '_grid': {'cells': list(cells)}}],
                'texts': [{'material_id': 'document', 'page_index': 1, 'text': text} for text in texts]}

    def test_arrow_mapping_and_missing_or_obscured_rows(self):
        for texts, expected in [(['arm -> PART-92', 'base → PART-31'], True),
                                (['arm → PART-31', 'base -> PART-92'], False),
                                (['arm → PART-92'], False),
                                (['arm → PART-92', 'base →'], None)]:
            with self.subTest(texts=texts):
                self.assertIs(chk_component_pairs({}, self.context(texts=texts)).ok, expected)

    def test_known_mismatch_is_not_hidden_by_unreadable_cell(self):
        cells = [{'row_id': 'arm', 'col_id': 'PART-92', 'state': 'unreadable'},
                 {'row_id': 'base', 'col_id': 'PART-92', 'state': 'present'}]
        self.assertIs(chk_component_pairs({}, self.context(cells=cells)).ok, False)
        cells[1]['col_id'] = 'PART-31'
        self.assertIsNone(chk_component_pairs({}, self.context(cells=cells)).ok)
