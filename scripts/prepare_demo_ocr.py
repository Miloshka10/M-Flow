"""Install and verify language data for the isolated demo's OCR worker."""
from hashlib import sha256
from pathlib import Path
from tempfile import gettempdir
from urllib.request import urlopen

BASE = ('https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/'
        '65727574dfcd264acbb0c3e07860e4e9e9b22185')
MODELS = {
    'eng': (4113088, '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'),
    'rus': (3861738, 'e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225'),
}


def prepare(folder):
    folder.mkdir(exist_ok=True, mode=0o700)
    for language, (size, digest) in MODELS.items():
        target = folder / f'{language}.traineddata'
        if target.is_file() and target.stat().st_size == size and sha256(target.read_bytes()).hexdigest() == digest:
            continue
        with urlopen(f'{BASE}/{target.name}', timeout=10) as response:
            data = response.read(size + 1)
        if len(data) != size or sha256(data).hexdigest() != digest:
            raise RuntimeError(f'OCR data verification failed for {language}.')
        temporary = target.with_suffix('.tmp')
        temporary.write_bytes(data)
        temporary.replace(target)
    return folder


if __name__ == '__main__':
    print(prepare(Path(gettempdir()) / 'mflow-demo-tessdata'))
