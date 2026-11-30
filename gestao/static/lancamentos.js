// Grade de lançamentos: nota ao vivo, navegação por teclado e colagem de colunas do Excel.
(function () {
  const form = document.getElementById('form-lancamentos');
  if (!form) return;
  const TETO = window.TETO || 110;
  const ROTULOS = { ok: 'Atingida', atencao: 'Atenção', abaixo: 'Abaixo', sem: 'Sem dados' };
  let alterado = false;

  // "1.234,5" / "1234.5" / "95%" -> número; "" -> null; inválido -> NaN
  function ler(txt) {
    txt = (txt || '').trim().replace('%', '').replace(/\s/g, '');
    if (!txt) return null;
    if (txt.includes(',')) txt = txt.replace(/\./g, '').replace(',', '.');
    return /^-?\d*\.?\d+$/.test(txt) ? parseFloat(txt) : NaN;
  }

  // Espelho de calculo.nota_mensal (Python).
  function nota(sentido, alvo, real) {
    if (real === null || alvo === null) return null;
    let n;
    if (sentido === 'menor') {
      if (real <= 0) return alvo > 0 ? TETO : 100;
      if (alvo <= 0) return 0;
      n = alvo / real * 100;
    } else {
      if (alvo <= 0) return real >= alvo ? 100 : 0;
      n = real / alvo * 100;
    }
    return Math.max(0, Math.min(TETO, n));
  }

  function status(n, tol) {
    if (n === null) return 'sem';
    if (n >= 100) return 'ok';
    if (n >= 100 - tol) return 'atencao';
    return 'abaixo';
  }

  function atualizar(tr) {
    const inA = tr.querySelector('.col-a'), inR = tr.querySelector('.col-r');
    const a = ler(inA.value), r = ler(inR.value);
    inA.classList.toggle('erro', Number.isNaN(a));
    inR.classList.toggle('erro', Number.isNaN(r));
    const alvo = a === null ? parseFloat(tr.dataset.alvo) : a;
    const n = Number.isNaN(a) || Number.isNaN(r) ? null : nota(tr.dataset.sentido, alvo, r);
    const st = status(n, parseFloat(tr.dataset.tol) || 0);
    const el = tr.querySelector('.nota');
    el.textContent = n === null ? '—' : n.toFixed(1).replace('.', ',');
    el.className = 'nota cor-' + st;
    tr.querySelector('.situacao').innerHTML = '<span class="selo selo-' + st + '">' + ROTULOS[st] + '</span>';
  }

  const linhas = Array.from(form.querySelectorAll('tr[data-sentido]'));
  linhas.forEach(atualizar);

  function coluna(input) {
    return Array.from(form.querySelectorAll(input.classList.contains('col-a') ? '.col-a' : '.col-r'));
  }

  form.addEventListener('input', (e) => {
    if (!e.target.matches('.col-a, .col-r')) return;
    e.target.classList.add('alterado');
    marcarAlterado();
    atualizar(e.target.closest('tr'));
  });

  form.addEventListener('keydown', (e) => {
    if (!e.target.matches('.col-a, .col-r')) return;
    const col = coluna(e.target), i = col.indexOf(e.target);
    let alvo = null;
    if ((e.key === 'Enter' && !e.shiftKey) || e.key === 'ArrowDown') alvo = col[i + 1];
    else if ((e.key === 'Enter' && e.shiftKey) || e.key === 'ArrowUp') alvo = col[i - 1];
    if (e.key === 'Enter') e.preventDefault(); // Enter não envia o formulário
    if (alvo) { e.preventDefault(); alvo.focus(); alvo.select(); }
  });

  // Colar várias linhas (coluna do Excel): preenche a partir do campo atual, para baixo.
  form.addEventListener('paste', (e) => {
    if (!e.target.matches('.col-a, .col-r')) return;
    const texto = (e.clipboardData || window.clipboardData).getData('text');
    const valores = texto.replace(/\r/g, '').split('\n');
    if (valores.length && valores[valores.length - 1] === '') valores.pop();
    if (valores.length < 2) return; // colagem simples: comportamento normal
    e.preventDefault();
    const col = coluna(e.target);
    let i = col.indexOf(e.target);
    valores.forEach((v) => {
      const campo = col[i++];
      if (!campo) return;
      campo.value = v.split('\t')[0].trim();
      campo.classList.add('alterado');
      atualizar(campo.closest('tr'));
    });
    marcarAlterado();
  });

  function marcarAlterado() {
    alterado = true;
    const aviso = document.getElementById('aviso-alteracoes');
    if (aviso) aviso.textContent = 'Há alterações não salvas.';
  }

  form.addEventListener('submit', (e) => {
    if (form.querySelector('input.erro')) {
      e.preventDefault();
      form.querySelector('input.erro').focus();
      alert('Há valores inválidos (destacados em vermelho). Use números como 95 ou 99,5.');
      return;
    }
    alterado = false;
  });
  window.addEventListener('beforeunload', (e) => { if (alterado) { e.preventDefault(); e.returnValue = ''; } });
})();
