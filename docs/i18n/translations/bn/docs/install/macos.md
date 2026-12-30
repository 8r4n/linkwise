# macOS-এর জন্য Linkwise মডেম প্রিভিউ

Linkwise দ্বিমুখী সফটওয়্যার মডেম, স্টেশন ডায়াগনস্টিক ও স্থানীয় সিমুলেশন দেয়। অডিও রাউটিং ও প্রেরণের সেটিংয়ের জন্য Station Setup দেখুন।

বর্তমান ইনস্টলারে কেবল সফটওয়্যার দিয়ে ব্যক্তিগত পরীক্ষার জন্য [চ্যাট এনক্রিপশনের বিকল্প](../../../../../../docs/install/encrypted-chat.md) রয়েছে। শুরুতে এনক্রিপশন বন্ধ থাকে। একবার ব্যবহারযোগ্য পরীক্ষামূলক পরিচয় নিবন্ধনের আগে `linkwise pki capabilities` দিয়ে ইনস্টল করা সংস্করণ যাচাই করুন। পুরোনো প্যাকেজে এই পরীক্ষামূলক সুবিধা নাও থাকতে পারে।

`v0.1.1-preview` সংস্করণে [ধাপে ধাপে সেটআপ](../../../../../../docs/install/encrypted-chat.md#guided-setup) নেই। `linkwise pki setup --help` কাজ করলে সাধারণ ব্যবহারকারী হিসেবে `linkwise pki setup demo` চালিয়ে মেমরিতে এনক্রিপ্ট করা চ্যাট ও স্বাক্ষরিত প্রাপ্তিস্বীকার পরীক্ষা করুন। স্টেশনের সার্টিফিকেটের অনুরোধ তৈরি করতে `linkwise pki setup` চালান।

## ইনস্টল বা আপডেট

1. Apple মেনু → About This Mac-এ চিপ বা প্রসেসর দেখুন। Apple silicon-এর জন্য `macos-arm64.pkg` বা Intel-এর জন্য `macos-x86_64.pkg` বেছে নিন।
2. Installer-এ প্যাকেজ খুলে নির্দেশনা অনুসরণ করুন। প্রশাসকের অ্যাকাউন্ট লাগে। একইভাবে নতুন প্যাকেজ চালিয়ে আপডেট করুন। স্টেশনের কনফিগারেশন নিজের হোম ডিরেক্টরিতে রাখুন।
3. Terminal খুলে নিচের কমান্ড চালান।

   ```sh
   /usr/local/bin/linkwise pki capabilities
   /usr/local/bin/linkwise-modemd --version
   /usr/local/bin/linkwise-modemd --simulate
   ```

`/usr/local/bin/linkwise` এবং `/usr/local/lib/linkwise`-এ থাকা সংশ্লিষ্ট লাইব্রেরি একসঙ্গে আপডেট করুন। শুধু প্রোগ্রামটি সরালে আপেক্ষিক পাথ ধরে লাইব্রেরি খুঁজে পেতে সমস্যা হতে পারে।

সিমুলেশন স্থানীয়ভাবে রেডিও ছাড়াই চলে। ডেভেলপমেন্ট প্যাকেজে স্বাক্ষর না-ও থাকতে পারে। macOS প্যাকেজ প্রত্যাখ্যান করলে সরবরাহকারীর কাছে স্বাক্ষরিত ও নোটারাইজ করা বিল্ড চান।

## স্টেশন সেট আপ করুন

কমান্ডের জন্য `man 8 linkwise-modemd` এবং কনফিগারেশন বিন্যাসের জন্য `man 5 linkwise-station` চালান। ডিভাইস বেছে নিতে ও `station.json` তৈরি করতে `/usr/local/share/doc/linkwise-modem/Station-setup.md` খুলুন। ক্যাপচার বাতিল হলে System Settings → Privacy & Security → Microphone-এ Terminal-এর অনুমতি দেখুন।

## মডেম লগইন এজেন্ট চালান

macOS 13 বা পরের সংস্করণে স্টেশনের কনফিগারেশন `~/Library/Application Support/Linkwise/station.json`-এ সেভ করে নিচের কমান্ড চালান।

```sh
"/Applications/Linkwise Station.app/Contents/MacOS/LinkwiseStation" enable
```

জানতে চাইলে মাইক্রোফোনের অনুমতি দিন এবং System Settings-এ ব্যাকগ্রাউন্ড আইটেম অনুমোদন করুন। নিবন্ধন দেখতে একই কমান্ডে `status` দিন। আনইনস্টল করার আগে `disable` দিয়ে নিবন্ধন বাতিল করুন।

## আনইনস্টল করুন

চলমান Linkwise কমান্ড বন্ধ করুন, তারপর ইনস্টল হওয়া ফাইল ও প্যাকেজের রসিদ মুছুন।

```sh
sudo rm -f /usr/local/bin/linkwise /usr/local/bin/linkwise-modemd \
  /usr/local/share/doc/linkwise-modem/Install.md \
  /usr/local/share/doc/linkwise-modem/LICENSE \
  /usr/local/share/doc/linkwise-modem/THIRD-PARTY-NOTICES.txt \
  /usr/local/share/doc/linkwise-modem/Station-setup.md \
  /usr/local/share/doc/linkwise-modem/encrypted-chat.md \
  /usr/local/share/doc/linkwise-modem/pki-issuer.md \
  /usr/local/share/doc/linkwise-modem/experimental-pq-chat.md \
  /usr/local/share/doc/linkwise-modem/pq-enrollment.md \
  /usr/local/share/doc/linkwise-modem/pq-proof-history.md \
  /usr/local/share/doc/linkwise-modem/chat.md \
  /usr/local/share/doc/linkwise-modem/pki.md \
  /usr/local/share/doc/linkwise-modem/secure-transfer.md \
  /usr/local/share/man/man1/linkwise.1 \
  /usr/local/share/man/man1/linkwise-chat.1 \
  /usr/local/share/man/man1/linkwise-mail.1 \
  /usr/local/share/man/man1/linkwise-pki.1 \
  /usr/local/share/man/man8/linkwise-modemd.8 \
  /usr/local/share/man/man5/linkwise-station.5
sudo rm -rf "/Applications/Linkwise Station.app"
if [ -d /usr/local/lib/linkwise ] && [ ! -L /usr/local/lib/linkwise ]; then
  sudo rm -f /usr/local/lib/linkwise/libaws_lc_fips_*_crypto.dylib
  sudo rmdir /usr/local/lib/linkwise
fi
sudo pkgutil --forget io.github.8r4n.linkwise.modem
```

হোম ডিরেক্টরিতে রাখা স্টেশনের ফাইলগুলো থাকবে।
