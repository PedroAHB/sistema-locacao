// Fila de revisão: marcar todas e o botão de lote, os itens que já estão nos grupos "Mesmo texto" (recolhidos), o lugar depois de cada ação, a linha em foco e os atalhos de teclado.
// (Antes ficava dentro de app/templates/pendencias.html; foi para um arquivo próprio na Fase 6.) O que DECIDE as coisas é feito de funções puras, no começo do arquivo: os testes rodam
// essas funções no Node (tests/test_fila_ritmo_e_quadro.py). O resto liga as funções à tela.
(function(){
  'use strict';

  // ------------------------------------------------------------------------------------------------ lógica pura
  const PARAMETROS_DO_AVISO = ['msg', 'tipo', 'sig'];            // o aviso do sistema viaja no endereço: não faz parte de "qual tela é esta"

  // Qual tela é esta (o caminho e os filtros, em ordem fixa e sem o aviso): o lugar guardado antes de uma ação só vale para a mesma tela.
  function chaveDaTela(caminho, busca){
    const p = new URLSearchParams(busca || '');
    PARAMETROS_DO_AVISO.forEach(k => p.delete(k));
    return caminho + '?' + Array.from(p.entries()).map(par => par[0] + '=' + par[1]).sort().join('&');
  }

  // A tela abriu por causa de uma ação (o sistema volta com o aviso no endereço)? Só então o lugar guardado é usado.
  function veioDeUmAviso(busca){ return new URLSearchParams(busca || '').has('msg'); }

  // A linha para onde seguir depois de uma ação: a primeira depois de `referencia` que não vai sumir (`descartados`); se não sobrou nenhuma depois, a anterior mais próxima; senão nenhuma.
  function proximaDepoisDe(ids, referencia, descartados){
    const fora = new Set(descartados || []);
    const i = ids.indexOf(referencia);
    if(i < 0) return null;
    for(let j = i + 1; j < ids.length; j++){ if(!fora.has(ids[j])) return ids[j]; }
    for(let j = i - 1; j >= 0; j--){ if(!fora.has(ids[j])) return ids[j]; }
    return null;
  }

  // Onde ficar quando a tela volta: na própria linha da ação, se ela ainda está aí (a ação não valeu, por exemplo um erro); senão na linha seguinte; senão em lugar nenhum.
  function escolherAlvo(salvo, presentes){
    const ha = new Set(presentes || []);
    if(salvo && salvo.atual && ha.has(salvo.atual)) return salvo.atual;
    if(salvo && salvo.proxima && ha.has(salvo.proxima)) return salvo.proxima;
    return null;
  }

  // A distância do topo da janela em que a linha fica depois de voltar: a mesma de antes, mas sempre à vista (nem colada no topo, nem no pé da janela).
  function topoDesejado(topo, alturaDaJanela){
    const maximo = Math.max(80, (alturaDaJanela || 0) - 160);
    return Math.min(Math.max(typeof topo === 'number' ? topo : 120, 80), maximo);
  }

  // O que cada tecla faz (fora dos campos de texto e sem Ctrl, Alt ou Cmd).
  const TECLAS = {j: 'proxima', k: 'anterior', x: 'marcar', a: 'aceitar', r: 'resolver', '/': 'buscar', n: 'proximo-motivo', '?': 'ajuda'};
  function acaoDaTecla(tecla, modificadores, digitando){
    if(digitando || typeof tecla !== 'string') return null;
    if(modificadores && (modificadores.ctrl || modificadores.meta || modificadores.alt)) return null;
    const t = tecla.length === 1 ? tecla.toLowerCase() : tecla;
    return Object.prototype.hasOwnProperty.call(TECLAS, t) ? TECLAS[t] : null;
  }

  const logica = {chaveDaTela, veioDeUmAviso, proximaDepoisDe, escolherAlvo, topoDesejado, acaoDaTecla, TECLAS};
  if(typeof module !== 'undefined' && module.exports){ module.exports = logica; return; }       // nos testes (Node) só a lógica

  // ------------------------------------------------------------------------------------------------ a tela
  const CHAVE_DO_LUGAR = 'fila-lugar';
  const VALIDADE_DO_LUGAR = 120000;                              // milissegundos: um lugar guardado há mais que isso não vale
  const form = document.getElementById('form-lote');
  const marcarTodas = document.getElementById('marcar-todas');
  const checks = Array.from(document.querySelectorAll('.chk-pendencia'));
  const btnLote = document.getElementById('btn-resolver-lote');
  const botoesDeDecisao = Array.from(document.querySelectorAll('[data-precisa-marcar]'));         // "Marcar como acessório" e "texto sem sentido": só valem com itens marcados

  const visivel = el => !!el && el.offsetParent !== null;
  const linhasDoQuadro = () => Array.from(document.querySelectorAll('#mesmo-texto tbody tr'));
  const linhasDeItem = () => Array.from(document.querySelectorAll('#form-lote tbody tr')).filter(tr => tr.querySelector('.chk-pendencia'));
  const todasAsLinhas = () => linhasDoQuadro().concat(linhasDeItem());

  // Quem é a linha: "p:<id do item da fila>" na tabela principal, "g:<texto>" no quadro "Mesmo texto".
  function idDaLinha(tr){
    const c = tr.querySelector('.chk-pendencia');
    if(c) return 'p:' + c.value;
    const d = tr.querySelector('input[name="descricao"]');
    return d ? 'g:' + d.value : null;
  }
  const acharLinha = id => todasAsLinhas().find(tr => idDaLinha(tr) === id) || null;

  // ---- os itens que já estão nos grupos acima ficam recolhidos (um botão mostra de novo)
  const alternarAgrupados = document.getElementById('alternar-agrupados');
  const linhasAgrupadas = checks.filter(c => c.hasAttribute('data-agrupado')).map(c => c.closest('tr')).filter(Boolean);
  linhasAgrupadas.forEach(tr => tr.classList.add('fila-no-grupo'));
  if(form && linhasAgrupadas.length) form.classList.add('fila-esconde-agrupados');

  // ---- marcar todas e o botão de lote
  function atualizarBotao(){
    const marcados = checks.filter(c => c.checked).length;
    botoesDeDecisao.forEach(b => { b.disabled = marcados === 0; });
    if(!btnLote) return;
    btnLote.disabled = marcados === 0;
    if(btnLote.dataset.acao === 'reabrir'){            // na aba Resolvidos o mesmo botão reabre os marcados
      btnLote.textContent = marcados ? `Reabrir ${marcados} ${marcados === 1 ? 'selecionado' : 'selecionados'}` : 'Reabrir selecionados';
      return;
    }
    btnLote.textContent = marcados
      ? `Marcar ${marcados} ${marcados === 1 ? 'selecionado como resolvido' : 'selecionados como resolvidos'}`
      : 'Marcar selecionados como resolvidos';
  }
  if(alternarAgrupados && form){
    alternarAgrupados.addEventListener('click', () => {
      const recolhidos = form.classList.toggle('fila-esconde-agrupados');           // true: voltaram a ficar recolhidos
      if(recolhidos) checks.filter(c => c.hasAttribute('data-agrupado')).forEach(c => { c.checked = false; });      // o que ficou escondido não pode ficar marcado
      alternarAgrupados.textContent = recolhidos ? 'Mostrar também' : 'Recolher de novo';
      alternarAgrupados.setAttribute('aria-expanded', recolhidos ? 'false' : 'true');
      atualizarBotao();
    });
  }
  if(marcarTodas){
    marcarTodas.addEventListener('change', () => {
      checks.filter(visivel).forEach(c => { c.checked = marcarTodas.checked; });             // só as linhas que se veem (as recolhidas não entram)
      atualizarBotao();
    });
  }
  checks.forEach(c => c.addEventListener('change', atualizarBotao));
  if(form){
    form.addEventListener('submit', (ev) => {
      // os botões de cada linha têm formaction próprio e não passam por aqui de fato mudar o destino do form: só o botão de lote, sem formaction,
      // usa a ação padrão do form (resolver-lote) e precisa de ao menos 1 selecionada
      const submitter = ev.submitter;
      const éLote = !submitter || !submitter.hasAttribute('formaction');
      if(éLote && checks.filter(c => c.checked).length === 0){
        ev.preventDefault();
        avisar('Selecione ao menos um item.');
      }
    });
  }

  // ---- a linha em foco (o teclado e o lugar depois de cada ação)
  let emFoco = null;
  // só a linha em foco tem botão azul, e só no principal dela (a sugestão ou a correção); nas outras linhas ele fica neutro (UI-04, 22/12/2026: eram dezenas de azuis na mesma tela)
  function pintar(tr, azul){
    const botao = tr && tr.querySelector('.fila-sugestao button[type="submit"], .fila-acao button[type="submit"]');
    if(!botao) return;
    botao.classList.toggle('btn-primary', azul);
    botao.classList.toggle('btn-ghost', !azul);
  }
  function focar(tr){
    if(emFoco){ emFoco.classList.remove('fila-em-foco'); pintar(emFoco, false); }
    emFoco = tr;
    if(tr){ tr.classList.add('fila-em-foco'); pintar(tr, true); }
  }
  // clicar numa linha, ou chegar a um campo dela pelo Tab, a põe em foco: o teclado continua dali
  ['click', 'focusin'].forEach(tipo => document.addEventListener(tipo, (ev) => {
    const tr = ev.target && ev.target.closest ? ev.target.closest('#mesmo-texto tbody tr, #form-lote tbody tr') : null;
    if(tr && tr !== emFoco && idDaLinha(tr)) focar(tr);
  }));

  // ---- o lugar depois de cada ação: antes de enviar, guarda a linha (e a seguinte); ao voltar, a tela abre na linha seguinte, em foco
  function guardarOLugar(botao){
    try{
      let referencia = botao && botao.closest ? botao.closest('tr') : null;
      let descartados;
      if(referencia && idDaLinha(referencia)){
        descartados = [idDaLinha(referencia)];                    // ação de uma linha só (o botão dela, o do grupo, o de corrigir, o de reabrir)
      }else{
        const marcados = checks.filter(c => c.checked);           // ação em lote: a linha de referência é a última marcada
        if(!marcados.length) return;
        descartados = marcados.map(c => 'p:' + c.value);
        referencia = marcados[marcados.length - 1].closest('tr');
      }
      const lista = (referencia.closest('#mesmo-texto') ? linhasDoQuadro() : linhasDeItem()).filter(visivel).map(idDaLinha);
      const salvo = {
        chave: chaveDaTela(location.pathname, location.search),
        atual: descartados.length === 1 ? descartados[0] : null,
        proxima: proximaDepoisDe(lista, idDaLinha(referencia), descartados),
        topo: referencia.getBoundingClientRect().top,
        em: Date.now(),
      };
      sessionStorage.setItem(CHAVE_DO_LUGAR, JSON.stringify(salvo));
    }catch(e){ /* sem armazenamento ou linha estranha: a tela só volta ao topo, como antes */ }
  }
  document.addEventListener('submit', (ev) => {
    const f = ev.target;
    if(f instanceof HTMLFormElement && (f.method || '').toLowerCase() === 'post') guardarOLugar(ev.submitter);
  }, true);

  function restaurarOLugar(){
    let salvo = null;
    try{
      salvo = JSON.parse(sessionStorage.getItem(CHAVE_DO_LUGAR) || 'null');
      sessionStorage.removeItem(CHAVE_DO_LUGAR);
    }catch(e){ return; }
    if(!salvo || !veioDeUmAviso(location.search) || salvo.chave !== chaveDaTela(location.pathname, location.search) || Date.now() - salvo.em > VALIDADE_DO_LUGAR) return;
    const visiveis = todasAsLinhas().filter(visivel);
    const id = escolherAlvo(salvo, visiveis.map(idDaLinha));
    const alvo = id ? visiveis.find(tr => idDaLinha(tr) === id) : null;
    if(!alvo) return;
    window.scrollTo(0, alvo.getBoundingClientRect().top + window.scrollY - topoDesejado(salvo.topo, window.innerHeight));
    focar(alvo);
  }
  restaurarOLugar();

  // ---- os atalhos de teclado
  function mover(passo){
    const lista = todasAsLinhas().filter(visivel).filter(tr => idDaLinha(tr));
    if(!lista.length) return;
    const i = emFoco ? lista.indexOf(emFoco) : -1;
    const novo = i < 0 ? (passo > 0 ? 0 : lista.length - 1) : Math.min(Math.max(i + passo, 0), lista.length - 1);
    focar(lista[novo]);
    lista[novo].scrollIntoView({block: 'nearest'});
  }
  function clicarNaLinha(seletor){
    if(!emFoco) return false;
    const botao = Array.from(emFoco.querySelectorAll(seletor)).find(visivel);
    if(!botao) return false;
    botao.click();
    return true;
  }
  function estaDigitando(alvo){
    if(!alvo) return false;
    if(alvo.isContentEditable) return true;
    if(alvo.tagName === 'TEXTAREA' || alvo.tagName === 'SELECT') return true;
    return alvo.tagName === 'INPUT' && !['checkbox', 'radio', 'button', 'submit'].includes((alvo.type || '').toLowerCase());
  }
  document.addEventListener('keydown', (ev) => {
    if(ev.repeat) return;
    const acao = acaoDaTecla(ev.key, {ctrl: ev.ctrlKey, meta: ev.metaKey, alt: ev.altKey}, estaDigitando(ev.target));
    if(!acao) return;
    if(acao === 'proxima') mover(1);
    else if(acao === 'anterior') mover(-1);
    else if(acao === 'marcar'){
      const c = emFoco && emFoco.querySelector('.chk-pendencia');
      if(c){ c.checked = !c.checked; c.dispatchEvent(new Event('change', {bubbles: true})); }
    }
    else if(acao === 'aceitar') clicarNaLinha('button[formaction$="/aceitar"]') || clicarNaLinha('form.fila-sugestao button[type="submit"]');
    else if(acao === 'resolver') clicarNaLinha('button[formaction$="/resolver"]');
    else if(acao === 'buscar'){
      const busca = document.getElementById('campo-busca-da-fila');
      if(busca){ ev.preventDefault(); busca.focus(); }
    }
    else if(acao === 'proximo-motivo'){
      const link = document.getElementById('proximo-motivo') || document.getElementById('ir-para-o-proximo') || document.getElementById('btn-comecar');
      if(link) location.href = link.href;
    }
    else if(acao === 'ajuda'){
      const dica = document.querySelector('#progresso-da-fila .ajuda');
      if(dica) dica.focus();
    }
  });
})();
