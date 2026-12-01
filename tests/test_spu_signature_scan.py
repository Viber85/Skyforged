import struct,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from spu_signature_scan import analyze

def elf():
    data=bytearray(1024)
    data[:6]=b"\x7fELF\x02\x02"
    struct.pack_into(">Q",data,32,64)
    struct.pack_into(">HH",data,54,56,1)
    struct.pack_into(">IIQQQQQQ",data,64,1,5,256,0x10000,0,768,768,16)
    return data

def origin(ls,sig):
    return f"[sky-spu-origin] pc=0x44 entry={ls:#x} entry_word=12345678 task=0 ovl=0 entry_bytes={sig.hex()}"

class SignatureTests(unittest.TestCase):
    def test_multiple_independent_signatures_same_delta(self):
        data=elf()
        a=bytes(range(16)); b=bytes(range(16,32))
        data[288:304]=a; data[352:368]=b
        report=analyze(bytes(data),[origin(0x4020,a),origin(0x4060,b),origin(0x4020,a)])
        self.assertEqual(report["observed_samples"],3)
        self.assertEqual(report["matched_entry_signatures"],2)
        self.assertEqual(report["candidates"][0]["ea_minus_ls"],"0xc000")
        self.assertEqual(report["candidates"][0]["distinct_signatures"],2)
    def test_repeated_signature_not_independent(self):
        data=elf(); a=bytes(range(16))
        data[288:304]=a; data[352:368]=a
        report=analyze(bytes(data),[origin(0x4020,a),origin(0x4060,a)])
        self.assertEqual(report["candidate_count"],0)
    def test_ignores_outside_segment_and_unaligned(self):
        data=elf(); a=bytes(range(16))
        data[160:176]=a; data[289:305]=a
        self.assertEqual(analyze(bytes(data),[origin(0x4020,a)])["matched_entry_signatures"],0)
    def test_rejects_bad_elf(self):
        with self.assertRaises(ValueError):
            analyze(b"invalid",[])

    def test_pc_words_disambiguate_repeated_entries(self):
        data=elf(); sig=bytes(range(16))
        data[288:304]=sig; data[544:560]=sig
        data[320:324]=bytes.fromhex("12345678")
        data[324:328]=bytes.fromhex("abcdef01")
        lines=[]
        for pc,word in [(0x4040,"12345678"),(0x4044,"abcdef01")]:
            lines.extend([f"[sky-policy] image=4 pc={pc:#x} word={word} entry=0x4020",
                          origin(0x4020,sig).replace("pc=0x44 ",f"pc={pc:#x} ")])
        report=analyze(bytes(data),lines)
        result=report["pc_correlations"][0]
        self.assertEqual(result["consistent_count"],1)
        self.assertEqual(result["consistent"][0]["entry_ea"],"0x10020")
        self.assertEqual(len(result["consistent"][0]["matched_pcs"]),2)
    def test_nonadjacent_policy_not_paired(self):
        data=elf(); sig=bytes(range(16)); data[288:304]=sig
        lines=["[sky-policy] image=4 pc=0x44 word=12345678 entry=0x4020","other log",origin(0x4020,sig)]
        self.assertEqual(analyze(bytes(data),lines)["pc_correlations"],[])
