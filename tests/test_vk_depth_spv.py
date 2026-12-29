"""vk_depth_spv.h: neutralise the NEAR_IS_MINUS_W depth epilogue in vertex shaders when NEAR_IS_ZERO is active.

Needs a C compiler and SPIRV-Tools (spirv-as, spirv-val, spirv-dis); skipped without them. The fixture is
hand-written (games/totk/android/gfx/depth_test.spvasm): no game shader code."""
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

GFX = Path(__file__).resolve().parents[1] / 'games/totk/android/gfx'
ENV = 'vulkan1.1'


@unittest.skipUnless(all(shutil.which(x) for x in ('cc', 'spirv-as', 'spirv-val', 'spirv-dis')), 'needs C compiler and SPIRV-Tools')
class DepthStripSpvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name)
        cls.probe = cls.path / 'probe'
        subprocess.run(['cc', '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-I' + str(GFX), str(GFX / 'test_vk_depth_spv.c'), '-o', str(cls.probe)],
                       check=True, capture_output=True, text=True)
        cls.text = (GFX / 'depth_test.spvasm').read_text()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def assemble(self, name, text):
        src, out = self.path / (name + '.spvasm'), self.path / (name + '.spv')
        src.write_text(text)
        subprocess.run(['spirv-as', '--target-env', ENV, str(src), '-o', str(out)], check=True, capture_output=True, text=True)
        subprocess.run(['spirv-val', '--target-env', ENV, str(out)], check=True, capture_output=True, text=True)
        return out

    def run_probe(self, source):
        fixed = self.path / (source.stem + '.fixed.spv')
        if fixed.exists():
            fixed.unlink()
        r = subprocess.run([str(self.probe), str(source), str(fixed)], capture_output=True, text=True)
        return r, fixed

    def dis(self, path):
        return subprocess.run(['spirv-dis', str(path)], check=True, capture_output=True, text=True).stdout

    def test_strips_minus_w_epilogue_and_is_idempotent(self):
        source = self.assemble('base', self.text)
        r, fixed = self.run_probe(source)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('result 1 ' , r.stdout)
        self.assertEqual(fixed.stat().st_size, source.stat().st_size)
        subprocess.run(['spirv-val', '--target-env', ENV, str(fixed)], check=True, capture_output=True, text=True)
        text = self.dis(fixed)
        fma_line = next(line for line in text.splitlines() if ' Fma ' in line)
        self.assertIn('%float_1', fma_line)
        self.assertIn('%float_0', fma_line)
        self.assertNotIn('%float_0_5', fma_line)

        r2, fixed2 = self.run_probe(fixed)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn('result 0 ' , r2.stdout)
        self.assertFalse(fixed2.exists())

    def test_leaves_runtime_near_zero_shader_untouched(self):
        text = self.text.replace('         %lv = OpLoad %float %res\n               OpStore %ac %lv',
                                 '         %lv = OpLoad %float %in_z\n               OpStore %ac %lv')
        r, fixed = self.run_probe(self.assemble('near_zero', text))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('result 0 ' , r.stdout)
        self.assertFalse(fixed.exists())

    def test_ignores_non_half_constant(self):
        text = self.text.replace('%m = OpFMul %float %w %c_half', '%m = OpFMul %float %w %c_qtr')
        r, fixed = self.run_probe(self.assemble('non_half', text))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('result 0 ' , r.stdout)
        self.assertFalse(fixed.exists())

    def test_ignores_non_fma_extinst(self):
        text = self.text.replace('Fma %a %c_half %c', 'FClamp %a %c_half %c')
        r, fixed = self.run_probe(self.assemble('non_fma', text))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('result 0 ' , r.stdout)
        self.assertFalse(fixed.exists())

    def test_ignores_wrong_output_component(self):
        text = self.text.replace('OpAccessChain %pf_out %gl_PerVertex %i0 %i2',
                                 'OpAccessChain %pf_out %gl_PerVertex %i0 %i1')
        r, fixed = self.run_probe(self.assemble('wrong_comp', text))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('result 0 ' , r.stdout)
        self.assertFalse(fixed.exists())

    def test_refuses_missing_zero_or_one_constant(self):
        text = self.text.replace('     %c_zero = OpConstant %float 0.0\n', '')
        r, fixed = self.run_probe(self.assemble('no_zero', text))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('result -1 ' , r.stdout)
        self.assertFalse(fixed.exists())

    def test_refuses_duplicate_matching_returns(self):
        text = """               OpCapability Shader
         %1 =  OpExtInstImport "GLSL.std.450"
               OpMemoryModel Logical GLSL450
               OpEntryPoint Vertex %main "main" %gl_PerVertex
               OpMemberDecorate %gl_PerVertex_t 0 BuiltIn Position
               OpDecorate %gl_PerVertex_t Block
       %void = OpTypeVoid
       %bool = OpTypeBool
         %fn = OpTypeFunction %void
      %float = OpTypeFloat 32
        %int = OpTypeInt 32 1
         %v4 = OpTypeVector %float 4
   %pf_func  = OpTypePointer Function %float
    %pf_out  = OpTypePointer Output %float
%gl_PerVertex_t = OpTypeStruct %v4
 %p_out_blk  = OpTypePointer Output %gl_PerVertex_t
%gl_PerVertex = OpVariable %p_out_blk Output
     %c_zero = OpConstant %float 0.0
     %c_half = OpConstant %float 0.5
      %c_one = OpConstant %float 1.0
     %c_qtr  = OpConstant %float 0.25
     %b_true = OpConstantTrue %bool
         %i0 = OpConstant %int 0
         %i2 = OpConstant %int 2
       %main = OpFunction %void None %fn
          %l = OpLabel
        %in_z = OpVariable %pf_func Function
        %in_w = OpVariable %pf_func Function
        %tmp1 = OpVariable %pf_func Function
        %res1 = OpVariable %pf_func Function
        %tmp2 = OpVariable %pf_func Function
        %res2 = OpVariable %pf_func Function
               OpStore %in_z %c_qtr
               OpStore %in_w %c_one
               OpSelectionMerge %after None
               OpBranchConditional %b_true %b1 %b2
         %b1 = OpLabel
         %w1 = OpLoad %float %in_w
         %m1 = OpFMul %float %w1 %c_half
               OpStore %tmp1 %m1
         %a1 = OpLoad %float %in_z
         %c1 = OpLoad %float %tmp1
         %f1 = OpExtInst %float %1 Fma %a1 %c_half %c1
               OpStore %res1 %f1
        %ac1 = OpAccessChain %pf_out %gl_PerVertex %i0 %i2
        %lv1 = OpLoad %float %res1
               OpStore %ac1 %lv1
               OpReturn
         %b2 = OpLabel
         %w2 = OpLoad %float %in_w
         %m2 = OpFMul %float %w2 %c_half
               OpStore %tmp2 %m2
         %a2 = OpLoad %float %in_z
         %c2 = OpLoad %float %tmp2
         %f2 = OpExtInst %float %1 Fma %a2 %c_half %c2
               OpStore %res2 %f2
        %ac2 = OpAccessChain %pf_out %gl_PerVertex %i0 %i2
        %lv2 = OpLoad %float %res2
               OpStore %ac2 %lv2
               OpReturn
      %after = OpLabel
               OpUnreachable
               OpFunctionEnd
"""
        r, fixed = self.run_probe(self.assemble('dup_ret', text))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('result -1 ' , r.stdout)
        self.assertFalse(fixed.exists())

    def test_refuses_truncated_or_bad_magic(self):
        bad = self.path / 'bad_magic.spv'
        bad.write_bytes(struct.pack('<5I', 0x12345678, 0x00010000, 0, 2, 0))
        r, fixed = self.run_probe(bad)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('result -1 ' , r.stdout)
        self.assertFalse(fixed.exists())

        trunc = self.path / 'trunc.spv'
        trunc.write_bytes(struct.pack('<6I', 0x07230203, 0x00010000, 0, 4, 0, (4 << 16) | 17))
        r2, fixed2 = self.run_probe(trunc)
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
        self.assertIn('result -1 ' , r2.stdout)
        self.assertFalse(fixed2.exists())


if __name__ == '__main__':
    unittest.main()
