"""Published AES/GCM vectors and independent native-Web-Crypto checks."""
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'webquiz'))
from webquiz_aes import AES
from webquiz_codec import _AESGCM


class BundledAESTests(unittest.TestCase):
    def test_fips197_aes256_block(self):
        key = bytes(range(32))
        plaintext = bytes.fromhex('00112233445566778899aabbccddeeff')
        self.assertEqual(bytes(AES(key).encrypt(plaintext)).hex(),
                         '8ea2b7ca516745bfeafc49904b496089')

    def test_nist_gcm_aes256_empty_and_full_block(self):
        cipher = _AESGCM(bytes(32))
        vectors = [(b'', '530f8afbc74536b9a963b4f1c4cb738b'),
                   (bytes(16), 'cea7403d4d606b6e074ec5d3baf39d18'
                               'd0d1c8a799996bf0265b98b5d48ab919')]
        for plaintext, expected in vectors:
            with self.subTest(length=len(plaintext)):
                data = cipher.encrypt(bytes(12), plaintext, b'')
                self.assertEqual(data.hex(), expected)
                self.assertEqual(cipher.decrypt(bytes(12), data, b''), plaintext)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for independent Web Crypto checks')
    def test_partial_blocks_and_aad_match_native_webcrypto(self):
        cases=[]
        for size in (0,1,15,16,17,31,32,33,1024):
            for aadsize in (0,1,15,16,17,33):
                key,nonce,data,aad=secrets.token_bytes(32),secrets.token_bytes(12),secrets.token_bytes(size),secrets.token_bytes(aadsize)
                encrypted=_AESGCM(key).encrypt(nonce,data,aad)
                cases.append([x.hex() for x in (key,nonce,data,aad,encrypted)])
        script='''const fs=require('fs');const {webcrypto}=require('crypto');
(async()=>{for(const [k,n,p,a,c] of JSON.parse(fs.readFileSync(0,'utf8'))){
const b=x=>Buffer.from(x,'hex');const key=await webcrypto.subtle.importKey('raw',b(k),'AES-GCM',false,['encrypt','decrypt']);
const opts={name:'AES-GCM',iv:b(n),additionalData:b(a),tagLength:128};
if(Buffer.from(await webcrypto.subtle.encrypt(opts,key,b(p))).toString('hex')!==c)throw Error('ciphertext mismatch');
if(Buffer.from(await webcrypto.subtle.decrypt(opts,key,b(c))).toString('hex')!==p)throw Error('plaintext mismatch');
}console.log('54 native comparisons passed');})().catch(e=>{console.error(e);process.exitCode=1});'''
        result=subprocess.run(['node','-e',script],input=json.dumps(cases),text=True,capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_authentication_and_nonce_validation(self):
        cipher=_AESGCM(bytes(32));nonce=bytes(12)
        encrypted=cipher.encrypt(nonce,b'private',b'context')
        for changed in (encrypted[:-1], encrypted[:-1]+bytes([encrypted[-1]^1])):
            with self.assertRaises(ValueError): cipher.decrypt(nonce,changed,b'context')
        with self.assertRaises(ValueError): cipher.decrypt(nonce,encrypted,b'other context')
        with self.assertRaises(ValueError): cipher.encrypt(bytes(11),b'',b'')
        with self.assertRaises(ValueError): _AESGCM(bytes(16))
