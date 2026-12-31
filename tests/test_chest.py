"""Chest302/routes.log and TG8_303/elbow.log regression cases."""
import struct
import unittest
from test_connections import sample
from test_merge import bundle,unit,read
from hd2_dismember_guard.core.chest import _rows
from hd2_dismember_guard.core.patcher import patch_unit_bytes,patch_bundle
from hd2_dismember_guard.core.rules import evaluate_vertex_dismemberment
from hd2_dismember_guard.core.stingray import UnitFile,UNIT_ID,murmur32_hash

class ChestTests(unittest.TestCase):
    def test_unverified_chest_never_reports_success(self):
        u=sample('Torso',('root','r_shoulder','r_clavicle'),('r_shoulder','r_clavicle'))
        t,g=u.to_bytes()
        x,y,r=patch_unit_bytes(t,g)
        self.assertEqual((x,y),(t,g))
        self.assertEqual((r.status,r.event_state),('skipped','blocked'))

    def test_missing_table_same_body_and_repeat(self):
        u=sample('Torso',('root','r_shoulder','r_clavicle'),('r_shoulder','r_clavicle'))
        liner=sample('Torso',('root','r_shoulder','r_clavicle'),('r_shoulder','r_clavicle'),_rows(2))
        b=bundle(u,liner)
        orig=b.to_bytes()
        self.assertEqual(patch_bundle(b,dry_run=True)[0].event_state,'restored')
        self.assertEqual(orig,b.to_bytes())
        r=patch_bundle(b)[0]
        self.assertEqual((r.event_state,r.lod_bits),('restored',{0:2}))
        self.assertEqual(read(b,1).conn_raw,_rows(2))
        once=b.to_bytes()
        self.assertEqual(patch_bundle(b)[0].status,'present')
        self.assertEqual(once,b.to_bytes())

    def test_missing_node_requires_matching_parent(self):
        u=sample('Torso',('root','r_elbow','r_clavicle'),('r_elbow','r_clavicle'),_rows(2))
        arm=sample('RightArm',('root','r_shoulder','r_clavicle'),('r_shoulder','r_clavicle'))
        self.assertEqual(patch_bundle(bundle(u,arm))[0].event_state,'blocked')
        raw=bytearray(arm.transform_raw)
        struct.pack_into('<HH',raw,16+128*3+4,1,2)
        arm.transform_raw=bytes(raw)
        b=bundle(u,arm)
        self.assertEqual(patch_bundle(b)[0].event_state,'checked')
        self.assertIn(murmur32_hash('r_shoulder'),read(b,1).transform_name_hashes)

    def test_conflicting_donor_tables(self):
        u=sample('Torso',('root','r_shoulder','r_clavicle'),('r_shoulder','r_clavicle'))
        a,b=[sample('Torso',('root','r_shoulder','r_clavicle'),('r_shoulder','r_clavicle'),_rows(k)) for k in (0,2)]
        pack=bundle(u,a,b)
        first=pack.get(1,UNIT_ID).toc_data
        self.assertEqual(patch_bundle(pack)[0].event_state,'blocked')
        self.assertEqual(first,pack.get(1,UNIT_ID).toc_data)

    def test_knee_elbow(self):
        for side,slot in [('l','LeftLeg'),('r','RightLeg')]:
            self.assertEqual(evaluate_vertex_dismemberment(slot,[side+'_elbow',side+'_foot'],[.001,.999]),
                             (1,[side+'_knee',side+'_foot']))

    def test_multiple_real_layers_and_atomicity(self):
        def make(slot,piece):
            u=unit(slot)
            u.cust_raw+=b'HelldiverCustomizationPieceType_'+piece+b'\0'
            return u
        pack=bundle(*(make(slot,piece) for slot in ('Torso','LeftArm') for piece in (b'Armor',b'Undergarment')))
        self.assertEqual(len(patch_bundle(pack,prevent_breakup=True)),4)
        self.assertEqual(len(read(pack,1).mesh_infos[0].sections),4)
        self.assertTrue(all(not s.num_indices for i in (2,3,4) for m in read(pack,i).mesh_infos for s in m.sections))
        arm=unit('LeftArm')
        arm.state_machine_ref=4
        pack=bundle(unit('Torso'),arm)
        before=pack.to_bytes()
        with self.assertRaises(ValueError):
            patch_bundle(pack,prevent_breakup=True)
        self.assertEqual(pack.to_bytes(),before)
