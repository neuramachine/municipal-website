from copy import deepcopy
import unittest

import document_investigation as navigation
from . import archive_locations,agent_source


class ArchiveLocations(unittest.TestCase):
    def setUp(self):
        self.text={"1":"Secrétariat\nConseil du district\n","2":"סדר יום\n"}
        self.packet=dict(agent_policy=agent_source.V5,review_format=2,format=".pdf",
            coverage=dict(pages=2,ocr=[]),excerpts=self.text,bound=dict(archive=True,sha="original"))
        self.doc=navigation.Document("original",2,{int(k):v for k,v in self.text.items()})
        self.result=dict(sha256="original",validation="independently_reviewed",
            proof=dict(source_sha256="original",original_sha256=navigation.digest(self.text),
                accepted={},passages=[],coordinates={}),
            readings=dict(initial=dict(rows=dict(title=dict(status="supported",refs=["t1:2","t2:1-1"])))))

    def test_preserve_review_mode_and_exact_offsets_even_on_long_lines(self):
        self.text["1"]="α"*1201+"\nnext"
        agent_source.archive_index(self.packet)
        source=agent_source.Source(self.packet)
        self.assertFalse(source.catalogue or source.text_first)
        self.assertEqual(source.location("t1:3-3")["text"],"next")
        self.packet["excerpts"]["2"]="changed"
        with self.assertRaisesRegex(ValueError,"archive index"):
            agent_source.Source(self.packet)

    def test_legacy_locator_is_not_a_new_reading(self):
        old=deepcopy(self.result)
        view=archive_locations.project(self.result,self.doc)
        self.assertEqual(view["anchors"]["t1:2"]["text"],"Conseil du district\n")
        self.assertEqual(view["index_origin"],"reconstructed")
        self.assertFalse(view["verified_originals"] or view["semantic_input"] or view["publication"])
        self.assertEqual(old,self.result)

    def test_no_upgrade_for_different_layout_text_coordinates_or_version(self):
        for damage in ("long","ocr","text","proof","wrong_version","other_original","partial"):
            result=deepcopy(self.result)
            text=dict(self.text)
            if damage=="long":
                text["2"]="α"*2002
                result["proof"]["original_sha256"]=navigation.digest(text)
            if damage=="text":text["2"]="another"
            if damage=="proof":result["proof"]["coordinates"]={"t1:2":{"start":0}}
            if damage=="wrong_version":result["catalogue_review"]=dict(investigation=0)
            if damage=="other_original":result["sha256"]="other"
            if damage=="partial":text.pop("2")
            doc=navigation.Document("original",2,{int(k):v for k,v in text.items()},
                                    ocr=[1] if damage=="ocr" else [])
            view=archive_locations.project(result,doc)
            self.assertNotEqual(view["index"],"current",damage)
            self.assertEqual(view["anchors"]["t1:2"]["status"],"unbound")
        self.packet["coverage"]["ocr"]=[2]
        agent_source.archive_index(self.packet)
        self.assertNotIn("archive_index",self.packet)
