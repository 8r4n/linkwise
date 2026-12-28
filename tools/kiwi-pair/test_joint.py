"""Regression tests for adjacent pilot aliases and conflicting results."""
import unittest,os
import numpy as np
from pair import LEN
from bench import scenario,observed
from clockrx import ClockModem,decode
from clockaudit import regression
from jointcaf import ALIAS,evaluate
from jointreplay import replay

class TestJoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=ClockModem(os.environ['PAIR_LIB'])
        cls.body,_,cls.sites=scenario(cls.m,80917,1,'flat')

    def test_wide_conflict(self):
        expected,_,result=regression(self.m)
        self.assertEqual(result['outputs']['a'],expected)
        self.assertIsNotNone(result['outputs']['b'])
        self.assertNotEqual(result['outputs']['b'],expected)
        self.assertEqual(result['decision'],'quarantine')
        self.assertIsNone(result['candidate'])

    def test_isolated_crc_candidate(self):
        # A lone CRC-valid body can slip past disagreement screening.
        from clockbench import prepare
        event,sites,_=prepare(self.m,6122722,96,False)
        x=observed(sites['perfect'],-16.5)
        result=decode(self.m,x,'fixed')
        self.assertEqual(result['decision'],'candidate')
        self.assertIsNone(result['outputs']['a'])
        self.assertIsNone(result['outputs']['b'])
        self.assertEqual(result['candidate'],'25fbdf2ea7f787a0de53c4e02b568d8b6525bae11c4e2e')
        self.assertNotEqual(result['candidate'],event['expected'])

    def test_opposing_aliases(self):
        x=observed(self.sites,-8)
        # Inject a known incorrect choice at each pilot peak. There is no
        # truth or CRC-guided selection in the ambiguity resolution itself.
        baseline=decode(self.m,x,'chirp')
        for i,(_,_,f) in enumerate(self.sites):
            shift=(-1 if i else 1)*ALIAS
            baseline['fits'][i].update(hz=f['hz']+shift,slope=0.,phi=f['phi'],
                                      start=f['start'])
        joint=evaluate(self.m,x,baseline)
        self.assertEqual(joint['lobes'],[-1,1])
        self.assertEqual(joint['outputs']['m'],self.body.hex())
        self.assertGreater(joint['peak'],joint['original'])

    def test_hf_only(self):
        x=observed(self.sites,-8)
        result,waves=replay(self.m,x)
        self.assertEqual(result['candidate'],self.body.hex())
        self.assertNotIn('wwvb',waves)
        self.assertNotIn('lf',result)
        self.assertTrue(result['joint']['peak']>=result['joint']['original'])
        self.assertEqual(result['joint']['outputs']['a'],result['original']['outputs']['a'])

    def test_shape(self):
        with self.assertRaises(ValueError):
            replay(self.m,[np.zeros(LEN,dtype=complex)]*2)
if __name__=='__main__':
    unittest.main()
