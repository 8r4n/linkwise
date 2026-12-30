"""Analytical checks for the time map and cross-band clock correction."""
import unittest,os
import numpy as np
from bench import N,scenario,observed
from clocks import U,RF,distort,correct,estimate,reference,codes,offset
from clockrx import ClockModem,decode,rotate,audio
from clockstats import paired
from pair import TAU,FS,LEN,data_audio
from clockreplay import replay

class TestClock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=ClockModem(os.environ['PAIR_LIB'])
        cls.body,_,cls.sites=scenario(cls.m,91307,3,'flat')

    def test_analytic_tone(self):
        f=748*FS/N
        dt=offset(U,.97,-.018)
        signal=np.exp(1j*TAU*f*U)
        target=np.exp(1j*TAU*(f*(U+39/FS)+(RF+f)*dt))
        y=distort(signal,39,.97,-.018)
        self.assertLess(np.max(abs(y-target)),1e-7)
        recovered=correct(y,39,.97,-.018)
        self.assertLess(np.max(abs(recovered-signal)[300:-300]),1e-6)

    def test_lf(self):
        for sign in [-1,1]:
            c=dict(epoch=sign*96,ppm=sign*.97,drift=sign*.019)
            y=reference(c,codes(101,1),101,1,0,wander_us=0,cn0=100.)
            obs,res=estimate(y)
            self.assertLess(abs(obs['epoch']-c['epoch']),17)
            self.assertLess(abs(obs['ppm']-c['ppm']),1.e-5)
            self.assertLess(abs(obs['drift']-c['drift']),1.e-6)
            self.assertLess(res,1.e-4)

    def test_zero(self):
        x=observed(self.sites,-15.)[0]
        np.testing.assert_array_equal(x,correct(distort(x,0,0,0),0,0,0))

    def test_hf_chirp(self):
        c=dict(epoch=-55,ppm=.38,drift=-.016)
        for s,n,t in self.sites:
            x=distort(s,**c).astype(np.complex64)
            f=self.m.search(x,True)
            self.assertLess(abs(f['start']+c['epoch']-t['start']),.2)
            self.assertLess(abs(f['slope']+RF*1e-6*c['drift']),.005)
            self.assertEqual(self.m.decode(audio(rotate(x,f))),self.body.hex())

    def test_fft(self):
        x=observed(self.sites,-15.)[0][:LEN]
        self.assertLess(np.max(abs(audio(x)-data_audio(x))),2.e-7)

    def test_replay(self):
        x=observed(self.sites,-6)
        clocks=[dict(epoch=q*82,ppm=q*.43,drift=q*.018) for q in (-1,1)]
        refs=[reference(c,codes(102,1),102,1,i) for i,c in enumerate(clocks)]
        hf=[distort(z,**c).astype(np.complex64) for z,c in zip(x,clocks)]
        log,_=replay(self.m,hf,refs)
        self.assertEqual(log['wwvb']['outputs']['m'],self.body.hex())
        self.assertEqual(log['candidate'],self.body.hex())

    def test_reject(self):
        with self.assertRaises(ValueError): estimate(np.zeros(100,complex))
        with self.assertRaises(ValueError): self.m.search(np.ones(LEN),False)
        with self.assertRaises(ValueError): correct(np.zeros(N),0,100,0)

    def test_paired(self):
        out=paired(np.zeros(6,bool),np.ones(6,bool))
        self.assertEqual(out,dict(rescues=6,losses=0,exact_p=.03125))
if __name__=='__main__':
    unittest.main()
