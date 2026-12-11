(() => {
  const form = document.getElementById('assessment-form');
  if (!form) return;
  const fields = [...form.querySelectorAll('select[name^="criterion_"]')];
  const bands = JSON.parse(form.dataset.bands);
  const jump = form.querySelector('[data-missing]');
  const progress = form.querySelector('progress');
  const firstMissing = () => fields.find(field => field.value === '');

  function updateTotal() {
    const filled = fields.filter(field => field.value !== '');
    const total = filled.reduce((sum, field) => sum + Number(field.value), 0);
    const complete = filled.length === fields.length;
    const grade = complete ? bands.find(([minimum]) => total >= minimum)[1] : null;
    form.querySelector('#assessment-total').textContent =
      `Итого: ${total} / ${form.dataset.maximum}` + (complete ? ` · Оценка: ${grade}` : '');
    progress.value = filled.length;
    form.querySelector('[data-count]').textContent = `Критерии · ${filled.length} из ${fields.length}`;
    jump.hidden = complete;
    for (const field of filled) field.removeAttribute('aria-invalid');
  }

  function showMissing() {
    const field = firstMissing();
    if (!field) return;
    field.focus({preventScroll: true});
    field.scrollIntoView({block: 'center'});
  }

  // Enter in the name field should never unpublish a student's grade.
  form.elements.student_name.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.isComposing) return;
    event.preventDefault();
    if (firstMissing()) showMissing();
    else form.elements.note.focus();
  });
  jump.addEventListener('click', showMissing);
  form.addEventListener('change', updateTotal);
  window.addEventListener('pageshow', updateTotal);
  form.addEventListener('submit', event => {
    if (event.submitter?.value !== 'published' || !firstMissing()) return;
    event.preventDefault();
    for (const field of fields) {
      if (field.value === '') field.setAttribute('aria-invalid', 'true');
    }
    form.querySelector('[data-count]').textContent = `Заполните ещё ${fields.length - progress.value} из ${fields.length}`;
    showMissing();
  });
  updateTotal();
})();
