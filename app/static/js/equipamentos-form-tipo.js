// Equipamento novo: mostra os preços de venda ou de locação conforme o tipo de negócio, e exige só os campos que aparecem (o que está oculto não pode travar o envio).
// (Antes ficava dentro de app/templates/equipamentos_form.html; foi para um arquivo próprio na Fase 6.)
const selTipoNegocio = document.getElementById('sel-tipo-negocio');
const blocoVenda = document.getElementById('bloco-preco-venda');
const blocoLocacao = document.getElementById('bloco-preco-locacao');
const campoTipoPrecificacao = document.getElementById('campo-tipo-precificacao');
const camposDaLocacao = document.querySelectorAll('#bloco-preco-locacao input, #sel-tipo-precificacao');   // tipo de precificação e os quatro preços
const campoPrecoVenda = document.getElementById('campo-preco-venda');
function atualizarTipoNegocio(){
  const ehVenda = selTipoNegocio.value === 'venda';
  camposDaLocacao.forEach(function(campo){ campo.required = !ehVenda; });
  campoPrecoVenda.required = ehVenda;
  blocoVenda.style.display = ehVenda ? '' : 'none';
  blocoLocacao.style.display = ehVenda ? 'none' : '';
  campoTipoPrecificacao.style.display = ehVenda ? 'none' : '';
  document.getElementById('campo-bloco-quantidade').style.display = ehVenda ? 'none' : '';      // acessório não tem controle de estoque
}
selTipoNegocio.addEventListener('change', atualizarTipoNegocio);
atualizarTipoNegocio();
