const sheet = document.querySelector('#material-sheet');
const draftPin = document.querySelector('#draft-pin');
if (sheet && draftPin) {
    const form = document.querySelector('.material-note-form');
    sheet.querySelector('img').addEventListener('click', event => {
        const bounds = event.currentTarget.getBoundingClientRect();
        const percent = ratio => Math.max(0, Math.min(100, Math.round(100 * ratio)));
        const x = percent((event.clientX - bounds.left) / bounds.width);
        const y = percent((event.clientY - bounds.top) / bounds.height);
        form.elements.x.value = x;
        form.elements.y.value = y;
        draftPin.style.left = x + '%';
        draftPin.style.top = y + '%';
        draftPin.hidden = false;
        form.querySelector('[data-pin-help]').textContent = 'Метка поставлена. Чтобы переместить её, нажмите на другое место.';
        form.elements.message.focus();
    });
    form.querySelector('[data-pin-help]').hidden = false;
}
