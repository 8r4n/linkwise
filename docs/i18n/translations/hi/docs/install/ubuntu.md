# Ubuntu के लिए Linkwise मॉडेम पूर्वावलोकन

Linkwise दोतरफ़ा सॉफ़्टवेयर मॉडेम, स्टेशन निदान और स्थानीय सिमुलेशन देता है। ऑडियो रूटिंग और प्रसारण सेटिंग के लिए Station Setup देखें।

मौजूदा इंस्टॉलर में केवल सॉफ़्टवेयर से निजी परीक्षण के लिए [चैट एन्क्रिप्शन का विकल्प](../../../../../../docs/install/encrypted-chat.md) शामिल है। डिफ़ॉल्ट रूप से एन्क्रिप्शन बंद रहता है। एक बार इस्तेमाल होने वाली परीक्षण पहचान दर्ज करने से पहले `linkwise pki capabilities` से इंस्टॉल किए गए संस्करण की जाँच करें। पुराने पैकेज में यह प्रायोगिक सुविधा उपलब्ध न भी हो सकती है।

`v0.1.1-preview` के बाद [चरणबद्ध सेटअप](../../../../../../docs/install/encrypted-chat.md#guided-setup) जोड़ा गया है। अगर `linkwise pki setup --help` काम करता है, तो अपने सामान्य खाते से `linkwise pki setup demo` चलाकर मेमोरी में एन्क्रिप्टेड चैट और हस्ताक्षरित प्राप्ति रसीदों की जाँच करें। स्टेशन के प्रमाणपत्र का अनुरोध बनाने के लिए `linkwise pki setup` चलाएँ।

## इंस्टॉल या अपडेट करें

आर्किटेक्चर पता करने के लिए `dpkg --print-architecture` चलाएँ। डाउनलोड की निर्देशिका में नीचे के कमांड चलाएँ और उदाहरण में सही पैकेज का फ़ाइलनाम रखें।

```sh
sudo apt install ./linkwise-modem_0.1.1_arm64.deb
linkwise pki capabilities
linkwise-modemd --version
linkwise-modemd --simulate
```

APT आवश्यक सिस्टम लाइब्रेरी इंस्टॉल करता है। अपडेट के लिए उसी कमांड के साथ नई फ़ाइल दें। सिमुलेशन बिना रेडियो के स्थानीय रूप से चलता है।

## स्टेशन सेट करें

कमांड के लिए `man 8 linkwise-modemd` और प्रारूप के लिए `man 5 linkwise-station` देखें। उपकरण चुनने और `station.json` बनाने के लिए `/usr/share/doc/linkwise-modem/Station-setup.md` खोलें। ऑडियो जाँच अपने डेस्कटॉप उपयोगकर्ता के रूप में चलाएँ, ताकि मौजूदा ऑडियो सत्र उपलब्ध रहे।

## मॉडेम सेवा चलाएँ

डेस्कटॉप स्टेशन के लिए कॉन्फ़िगरेशन `~/.config/linkwise/station.json` में सहेजें और नीचे के कमांड चलाएँ।

```sh
linkwise-modemd --check-config "$HOME/.config/linkwise/station.json"
linkwise-modemd --check-station "$HOME/.config/linkwise/station.json"
systemctl --user enable --now linkwise-modem.service
journalctl --user -u linkwise-modem.service -n 50
```

समर्पित स्टेशन के लिए प्रशासक के स्वामित्व वाली कॉन्फ़िगरेशन और प्रोफ़ाइल फ़ाइलें `/etc/linkwise` में रखें। सेवा को उन्हें पढ़ने और निर्धारित ALSA इनपुट तथा आउटपुट तक सीधे पहुँचने की अनुमति चाहिए। एक ही उपकरण और पोर्ट जोड़ी के लिए एक सेवा चलाएँ।

> सिस्टम सेवा का उपयोग केवल रिसेप्शन की जाँच के लिए करें और `bandwidth` हटा दें। दोतरफ़ा संचार के लिए उपयोगकर्ता सेवा चलाएँ। देखें [#166](https://github.com/8r4n/linkwise/issues/166)

```sh
linkwise-modemd --check-config /etc/linkwise/station.json
sudo systemctl enable --now linkwise-modem.service
sudo journalctl -u linkwise-modem.service -n 50
```

`bandwidth` होने पर दोनों पोर्ट IPv4 लूपबैक पर खुलते हैं। उसके बिना कमांड पोर्ट JSON में रिसेप्शन निदान देता है। उसे `nc 127.0.0.1 8300` से पढ़ें।

## अनइंस्टॉल करें

Linkwise की चालू कमांड बंद करें और `sudo apt remove linkwise-modem` चलाएँ। होम निर्देशिका की स्टेशन फ़ाइलें बनी रहेंगी।
