import rpm,re,glob
from pathlib import Path
package=glob.glob('linkwise-modem-0*.aarch64.rpm')[0]
t=rpm.TransactionSet(); t.setVSFlags(rpm._RPMVSF_NOSIGNATURES)
with open(package,'rb') as f: h=t.hdrFromFdno(f.fileno())
for name,tag in [('systemd_user_post','POSTIN'),('systemd_user_preun','PREUN'),('systemd_user_postun_with_restart','POSTUN')]:
    raw=rpm.expandMacro(f'%{name} linkwise-modem.service')
    script=h[tag]
    assert raw.strip() in script, (name,repr(raw),repr(script))
    print(f'{name}: complete concrete Fedora macro body occurs in RPM {tag} after stripping only surrounding whitespace.')
    print('  macro with punctuation visible',repr(raw[-33:]))
    print('  RPM script with punctuation visible',repr(script[-33:]))
    if tag in ('POSTIN','PREUN'):
        rex=re.compile(re.escape(rpm.expandMacro(f'%{name} .*.service')).replace(r'\.\*','.*')[2:],re.M)
        print('  FedoraReview 0.12 original regex:', bool(rex.search(script)))
        print('  same regex with two trailing newlines supplied:', bool(rex.search(script+' \n\n')))
    print('  command(s)', [line.strip() for line in raw.splitlines() if 'systemd-update-helper ' in line])
