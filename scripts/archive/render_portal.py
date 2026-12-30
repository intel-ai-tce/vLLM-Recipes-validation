"""Combine generated dashboard pages without changing their original URLs."""
import argparse
from pathlib import Path


def main():
    p=argparse.ArgumentParser(); p.add_argument('wiki',type=Path); a=p.parse_args()
    parts=['# vLLM Recipes Validation Dashboard']
    for name,title in [('Major-Validation-Dashboard','Major Version Validation'),('Sweep-Results-Dashboard','Sweeping Results')]:
        path=a.wiki/(name+'.md')
        if path.exists():
            lines=path.read_text().splitlines()
            if name == 'Sweep-Results-Dashboard':
                # Also handle a dashboard generated before the filtering update.
                for i, line in enumerate(lines):
                    if line.strip().lower() == '## unresolved / incomplete runs':
                        lines = lines[:i]
                        break
            body='\n'.join('#'+l if l.startswith('#') else l for l in lines[1:]); parts.append('## '+title+'\n\n'+body)
        else: parts.append('## '+title+'\n\nNot published yet.')
    (a.wiki/'Home.md').write_text('\n\n'.join(parts)+'\n')

if __name__=='__main__': main()
