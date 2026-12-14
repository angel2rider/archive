# 4KHDHub link decode — the cipher is static

`greenmotors.club/?id=<BLOB>` does not carry ciphertext of the destination. The BLOB is an
opaque handle the host trades for a session token; the token is then decoded client-side with
a fixed scheme:
```
TOKEN --b64--> S1 --b64--> S2 --ROT13(letters only)--> S3 --b64--> JSON
JSON = {"w": <wait secs>, "l": <landing>, "o": <b64 destination>}
```

Result on `16` anchors: **16 decoded**, no browser, no key material.

| # | quality | label | wait | destination |
|---|---|---|---|---|
| 0 | 4K HDR | Download HubCloud | 10 | https://hubcloud.mov/drive/jmyer2hflmrfef5 |
| 1 | 4K HDR | Download HubDrive | 10 | https://hubdrive.blog/file/43993754189 |
| 2 | 1080p | Download HubCloud | 10 | https://hubcloud.mov/drive/us1rbbioeababhh |
| 3 | 1080p | Download HubDrive | 10 | https://hubdrive.blog/file/23726714935 |
| 4 | 2160p | Download HubCloud | 10 | https://hubcloud.mov/drive/ksdiioxl3tsrkx1 |
| 5 | 2160p | Download HubDrive | 10 | https://hubdrive.blog/file/27381991038 |
| 6 | 2160p | Download HubCloud | 10 | https://hubcloud.mov/drive/5fsk7ntxnxe4ejz |
| 7 | 2160p | Download HubDrive | 10 | https://hubdrive.blog/file/23635107860 |
| 8 | 1080p | Download HubCloud | 10 | https://hubcloud.mov/drive/smbr1qkbcgixciu |
| 9 | 1080p | Download HubDrive | 10 | https://hubdrive.blog/file/19140127683 |
| 10 | 2160p | Download HubCloud | 10 | https://hubcloud.mov/drive/8ikr38k3h2e22w1 |
| 11 | 2160p | Download HubDrive | 10 | https://hubdrive.blog/file/12941220626 |
| 12 | 1080p | Download HubCloud | 10 | https://hubcloud.mov/drive/oiioi1ttmw66716 |
| 13 | 1080p | Download HubDrive | 10 | https://hubdrive.blog/file/7531195306 |
| 14 | 2160p | Download HubCloud | 10 | https://hubcloud.mov/drive/o29o266m2bikvs9 |
| 15 | 2160p | Download HubDrive | 10 | https://hubdrive.blog/file/3579820979 |

## Second stage (not part of the decode)

`hubcloud.mov/drive/<id>` and `hubdrive.blog/file/<id>` are real file pages: the `<title>` is the
exact release name, e.g. *Thunderbolts (2025) 2160p UHD BluRay REMUX DV HDR 10bit HEVC [Hindi-Tamil-
Telugu …] x265 (CiNEPHiLES-4kHDHub).mkv*. Neither page contains a link in its HTML; hubcloud carries a
`gamerxyt.com/hubcloud.php?host=hubcloud&id=<id>&token=…` button which returns another HTML page
protected by a `recaptcha/v4_enc.js` script. So the final file URL is a separate, JS-gated stage —
the decode above gets you to the right file page and the exact filename, which is enough to identify
and later verify a release.
