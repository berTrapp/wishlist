<p align="center">
  <img src="public/icons/icon-192.png" width="88" alt="" />
</p>

<h1 align="center">WishList</h1>

<p align="center">
  Lista de desejos que mostra <b>quando</b> cada produto cabe no seu bolso.<br />
  O produto aparece em 3D no topo do gráfico do preço, comparado entre lojas, com as formas de pagamento e o peso na sua sobra do mês.
</p>

<p align="center">
  <a href="https://wishlist-two-sigma.vercel.app/demo"><b>Ver a demonstração</b></a>
  ·
  <a href="https://wishlist-two-sigma.vercel.app">Abrir o app</a>
</p>

![Tela inicial da WishList](docs/telas/inicio-desktop.png)

## O que ela faz

- **Linha do tempo em montanhas.** Cada pico é um desejo em 3D, posicionado no mês em que dá para comprar. A altura do pico é o preço.
- **Caminho até o produto.** Colunas com o dinheiro já guardado e os meses simulados sobem até o preço, e o produto fica girando no topo.
- **Sobra do mês.** Você informa quanto sobra por mês e quanto quer guardar para cada desejo. O app calcula a data, o peso de cada compra e a próxima conquista.
- **Preços entre lojas.** Amazon, Mercado Livre, Shopee, Magazine Luiza e TikTok Shop, com total no Pix e frete, parcelas sem juros, 12x com juros e quanto cada parcela pesa na sobra.
- **Botão "Salvar na WishList".** Um favorito lê nome, foto e preço da página da loja e manda para a lista. No Android, o Compartilhar das lojas também funciona.
- **Simulador.** Mude a porcentagem guardada e veja a data andar. Também mostra o cenário com uma promoção de 10%.
- **Conta e vários aparelhos.** Login por email ou Google, com cada pessoa vendo só os próprios dados.
- **App instalável.** Ícone na tela inicial, abre sem internet e tem atalho para adicionar um desejo.

<table>
  <tr>
    <td width="50%"><img src="docs/telas/item-desktop.png" alt="Página de um desejo" /></td>
    <td width="50%"><img src="docs/telas/botao-salvar.png" alt="Página do botão Salvar na WishList" /></td>
  </tr>
</table>

<p align="center">
  <img src="docs/telas/inicio-celular.png" width="260" alt="Tela inicial no celular" />
  &nbsp;&nbsp;
  <img src="docs/telas/item-celular.png" width="260" alt="Página do desejo no celular" />
</p>

## Como é feita

| Parte | Tecnologia |
| --- | --- |
| Interface | React 19, TypeScript, Vite, React Router |
| 3D | Three.js com React Three Fiber (modelos procedurais por tipo de produto) |
| Conta e dados | Supabase: Auth (email e Google), Postgres com RLS, Edge Functions |
| App | PWA com manifesto, service worker e `share_target` |
| Hospedagem | Vercel |

```
src/
  pages/        Home, Item, Login, Botão Salvar, Privacidade e Termos
  components/   linha do tempo, resumo do mês, gráficos, diálogo de novo desejo
  three/        cena 3D e formas dos produtos
  state/        WishStore (modo demonstração no navegador ou modo nuvem no Supabase) e sessão
  lib/          contas de juros, parcelas e prazos, favorito, instalação
supabase/
  migrations/   tabelas, regras de acesso por usuário e gatilho de perfil
  functions/    read-product (leitura de produto pelas APIs das lojas)
public/
  manifest.webmanifest, sw.js, ícones e imagem de prévia
```

### Decisões que valem contar

- **Por que um favorito em vez de raspar as lojas.** Testei ler as páginas a partir do servidor: a Amazon respondeu 503, o Magalu 403 e o Mercado Livre pediu verificação de conta. No navegador da pessoa as lojas não bloqueiam, então a captura acontece ali (`src/lib/bookmarklet.ts`) e só o resultado vai para o app.
- **Dois modos com a mesma interface.** O `WishStore` funciona igual com dados de exemplo no navegador (a demonstração, sem conta) e com o Supabase. A vitrine nunca depende de login.
- **Segurança no banco.** Todas as tabelas têm RLS com `(select auth.uid())`, e as tabelas filhas conferem que o desejo pertence ao mesmo usuário.

## Rodando

```bash
npm install
cp .env.example .env.local   # URL e chave publicável do Supabase; sem elas, abre só a demonstração
npm run dev
```

As migrações estão em `supabase/migrations` e podem ser aplicadas com a CLI do Supabase (`supabase db push`).

## Próximos passos

- Atualização diária dos preços pelas APIs oficiais (Mercado Livre e Shopee) e alertas de queda.
- Modelos 3D gerados a partir da foto do produto (TRELLIS).

---

[Política de privacidade](https://wishlist-two-sigma.vercel.app/privacidade) · [Termos de uso](https://wishlist-two-sigma.vercel.app/termos)
