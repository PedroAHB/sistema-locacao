// Ordem de serviço nova: unidades, planos, horímetro e a confirmação de quantidade.
// (Antes ficava dentro de app/templates/manutencao_os_form.html; foi para um arquivo próprio na Fase 6.)
(function(){
  var DADOS = JSON.parse(document.getElementById("dados-da-pagina").textContent);
  var UNIDADES = DADOS.unidades;
  var PLANOS = DADOS.planos;
  var PRESET = { unidade: DADOS.unidadeInicial, plano: DADOS.planoInicial };
  var selEquip = document.getElementById('sel-equip'), selUnid = document.getElementById('sel-unidade');
  var selTipo = document.getElementById('sel-tipo'), selPlano = document.getElementById('sel-plano');
  var campoUnid = document.getElementById('campo-unidade'), campoQtd = document.getElementById('campo-quantidade');
  var campoPlano = document.getElementById('campo-plano'), campoHor = document.getElementById('campo-horimetro');
  var inpHor = document.getElementById('inp-horimetro'), hintHor = document.getElementById('hint-horimetro');
  var hintUnid = document.getElementById('hint-unidade');
  var SEM_TOTAL = DADOS.semTotal;
  var LIMITE_QTD = DADOS.limiteQuantidade;
  var inpQtd = document.getElementById('inp-quantidade'), confQtd = document.getElementById('confirma-quantidade'), hintQtd = document.getElementById('hint-quantidade');

  // equipamento sem quantidade total cadastrada e muitas peças: aparece a caixa "Confirmo a quantidade"
  function atualizarConfirmacaoQuantidade(){
    var semTotal = campoQtd.style.display !== 'none' && SEM_TOTAL.indexOf(parseInt(selEquip.value)) >= 0;
    var precisa = semTotal && parseInt(inpQtd.value) > LIMITE_QTD;
    confQtd.style.display = precisa ? '' : 'none';
    if(!precisa) confQtd.querySelector('input').checked = false;
    // sem a quantidade total, qualquer peça parada já bloqueia o equipamento inteiro para contratos novos: a pessoa precisa saber disso antes de salvar
    hintQtd.textContent = semTotal
      ? 'Este equipamento não tem a quantidade total cadastrada: com qualquer peça parada, o sistema bloqueia o equipamento inteiro para novos contratos. Cadastre a quantidade total (Equipamentos → Editar) para bloquear só as peças paradas.'
      : '';
  }

  function fmt(v){ return v == null ? '' : Number(v).toLocaleString('pt-BR', {maximumFractionDigits: 1}) + ' h'; }

  function unidadeAtual(){
    var lista = UNIDADES[selEquip.value] || [];
    return lista.find(function(u){ return String(u.id) === selUnid.value; }) || null;
  }

  function atualizarPlanos(){
    var eq = parseInt(selEquip.value), un = selUnid.value ? parseInt(selUnid.value) : null;
    selPlano.innerHTML = '<option value="">Sem plano (manutenção avulsa)</option>';
    PLANOS.filter(function(p){ return p.equipamento_id === eq && (p.unidade_id === null || p.unidade_id === un); })
      .forEach(function(p){
        var o = document.createElement('option'); o.value = p.id; o.textContent = p.nome;
        if(PRESET.plano === p.id) o.selected = true;
        selPlano.appendChild(o);
      });
  }

  function atualizarHorimetro(){
    var u = unidadeAtual();
    campoHor.style.display = (u && u.horimetro_ativo) ? '' : 'none';
    if(!(u && u.horimetro_ativo)) inpHor.value = '';   // campo escondido ainda é enviado: um número esquecido nele seria recusado
    if(u && u.horimetro_ativo){
      hintHor.textContent = u.horimetro_atual != null ? 'Leitura atual: ' + fmt(u.horimetro_atual) : 'Esta unidade ainda não tem leitura registrada.';
    }
    // a leitura de referência do aviso de salto acompanha a unidade escolhida
    inpHor.setAttribute('data-horimetro-atual', (u && u.horimetro_ativo && u.horimetro_atual != null) ? u.horimetro_atual : '');
    inpHor.dispatchEvent(new Event('horimetro-referencia-mudou', {bubbles: true}));
    hintUnid.textContent = (u && u.parada) ? 'Esta unidade já tem a ' + u.parada + ' em andamento.' : '';
  }

  function atualizarEquipamento(){
    var lista = UNIDADES[selEquip.value] || [];
    var tem = lista.length > 0;
    campoUnid.style.display = tem ? '' : 'none';
    campoQtd.style.display = (selEquip.value && !tem) ? '' : 'none';
    selUnid.required = tem;
    selUnid.innerHTML = '<option value="">Selecione a unidade…</option>';
    lista.forEach(function(u){
      var o = document.createElement('option'); o.value = u.id;
      o.textContent = u.patrimonio + (u.parada ? ' — já em manutenção (' + u.parada + ')' : '') + (u.horimetro_ativo ? ' — ' + (u.horimetro_atual != null ? fmt(u.horimetro_atual) : 'sem leitura') : '');
      if(PRESET.unidade === u.id) o.selected = true;
      selUnid.appendChild(o);
    });
    atualizarPlanos(); atualizarHorimetro(); atualizarConfirmacaoQuantidade();
  }

  function atualizarTipo(){
    var t = selTipo.value;
    campoPlano.style.display = (t === 'preventiva') ? '' : 'none';
    if(t !== 'preventiva') selPlano.value = '';
    document.getElementById('campo-causa').style.display = (t === 'corretiva') ? '' : 'none';
    var rot = document.getElementById('rotulo-problema'), txt = document.getElementById('txt-problema');
    if(t === 'corretiva'){ rot.innerHTML = 'Descrição do problema <span class="req">obrigatório</span>'; txt.required = true; txt.placeholder = 'O que aconteceu? (ex.: não liga, vazando óleo, barulho no motor)'; }
    else { rot.textContent = 'Descrição (opcional)'; txt.required = false; txt.placeholder = t === 'inspecao' ? 'ex.: inspeção após devolução' : 'ex.: troca de óleo e filtro'; }
  }

  selEquip.addEventListener('change', function(){ PRESET.unidade = null; atualizarEquipamento(); });
  selUnid.addEventListener('change', function(){ PRESET.plano = null; atualizarPlanos(); atualizarHorimetro(); });
  selTipo.addEventListener('change', atualizarTipo);
  inpQtd.addEventListener('input', atualizarConfirmacaoQuantidade);
  // depois de uma recusa, a tela devolve os valores que a pessoa tinha digitado (base.html): a caixa precisa reaparecer
  document.querySelector('form[action="/manutencao/os/nova"]').addEventListener('locacao:restaurado', atualizarConfirmacaoQuantidade);
  atualizarEquipamento(); atualizarTipo();

  // UI-10: o resumo da barra de salvar (o tipo, o equipamento e a unidade ou a quantidade)
  var formulario = document.querySelector('form[action="/manutencao/os/nova"]');
  function atualizarResumoDaBarra(){
    var u = unidadeAtual(), qtd = parseInt(inpQtd.value) || 1, tipo = document.createElement('strong');
    tipo.textContent = selTipo.selectedOptions[0].textContent.split(' (')[0];
    var partes = selEquip.value ? [selEquip.selectedOptions[0].textContent, u ? u.patrimonio : (campoQtd.style.display !== 'none' && qtd > 1 ? qtd + ' peças' : '')] : ['escolha o equipamento'];
    document.getElementById('resumo-da-barra').replaceChildren(tipo, partes.filter(Boolean).map(function(p){ return ' · ' + p; }).join(''));
  }
  ['input', 'change', 'locacao:restaurado'].forEach(function(evento){ formulario.addEventListener(evento, atualizarResumoDaBarra); });
  atualizarResumoDaBarra();
})();
