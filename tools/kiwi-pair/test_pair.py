"""Offline unit and integration checks. Set PAIR_LIB to the absolute .so path."""
import os
import unittest
import numpy as np
from pair import Modem,receive,align,phase,LEAD,SYMBOL,LEN,data_audio
from bench import scenario,observed
from report import threshold

class TestPair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=Modem(os.environ['PAIR_LIB'])
        cls.body,cls.raw,cls.branches=scenario(cls.m,91082,0,'flat')

    def test_schedule(self):
        self.assertEqual(self.m.symbols.tolist(),
                         list(range(4))+[4+(104*k+93)//11 for k in range(24)])
        self.assertEqual((self.m.offsets+32).tolist(),
                         [32,33,34,35,28,28,37,33,29,34,36,37,37,31,34,27,
                          32,33,29,30,33,31,27,33,31,35,34,34])

    def test_native_roundtrip(self):
        self.assertEqual(self.m.decode(self.raw[4096:]),self.body.hex())
        self.assertEqual(len(self.raw),232*1024)

    def test_signed_caf(self):
        for s,n,f in self.branches:
            est=self.m.acquire(s)
            self.assertLess(abs(f['start']-est['start']),.15)
            self.assertLess(abs(f['hz']-est['hz']),.002)
            self.assertLess(abs(np.angle(phase(f['phi']-est['phi']))),.04)

    def test_inverted(self):
        s=self.branches[0][0]
        y=receive(self.m,s,-s)
        self.assertEqual(y['unique'],[self.body.hex()])
        self.assertEqual(y['outputs']['m'],self.body.hex())
        self.assertIsNone(self.m.decode(np.zeros_like(self.raw[4096:])))

    def test_duplicates(self):
        for db in (-16,-13,-8):
            a=observed(self.branches,db)[0]
            y=receive(self.m,a,a)
            self.assertEqual(y['outputs']['m'],y['outputs']['a'])
            self.assertEqual(y['outputs']['soft'],y['outputs']['a'])

    def test_soft_equivalence(self):
        for db in (-15,-13,-11):
            a,b=[data_audio(align(z,self.m.acquire(z))) for z in observed(self.branches,db)]
            self.assertEqual(self.m.decode(a),self.m.soft(a,b,1.))
            self.assertEqual(self.m.decode(b),self.m.soft(a,b,0.))

    def test_bad_inputs(self):
        with self.assertRaises(ValueError): self.m.acquire(np.zeros(LEN))
        with self.assertRaises(ValueError): self.m.acquire(np.zeros(LEN-1,complex))
        with self.assertRaises(ValueError): self.m.acquire(np.full(LEN,complex(np.nan)))
        with self.assertRaises(ValueError): receive(self.m,np.zeros(LEN),np.zeros(LEN+1))

    def test_censored_threshold(self):
        draws=np.array([[0,.95,.94,1],[.95,1,1,1],[0,.98,1,.93],[.7,.95,1,1]])
        np.testing.assert_allclose(threshold(draws,np.array([-14,-13,-12,-11])),
                                   [-11,np.nan,np.nan,-13],equal_nan=True)

if __name__=='__main__':
    unittest.main()
