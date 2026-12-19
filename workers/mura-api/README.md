# Mura API — Cloudflare Worker (Pagamentos e Webhooks)

Worker responsável por processar checkout Mercado Pago (PIX, Cartão e Assinatura) e receber webhooks oficiais para liberação segura de assinaturas na tabela `allowed_cpfs` usando `SUPABASE_SERVICE_ROLE_KEY`.

## Variáveis de Ambiente Obrigatórias (Secrets / Wrangler)

Configure via `wrangler secret put <NOME>` ou painel do Cloudflare Workers (nunca commitar valores reais):

- `SUPABASE_URL`: URL do projeto Supabase (ex.: `https://xyz.supabase.co`)
- `SUPABASE_SERVICE_ROLE_KEY`: Chave `service_role` do Supabase (usada exclusivamente no Worker para escrever em `allowed_cpfs`)
- `MP_ACCESS_TOKEN`: Access Token de produção do Mercado Pago
- `MP_WEBHOOK_SECRET`: Assinatura secreta configurada no painel de Webhooks do Mercado Pago (usada para validar HMAC-SHA256 de `x-signature`)
- `ALLOWED_ORIGINS`: Lista separada por vírgula dos domínios oficiais permitidos no CORS (ex.: `https://mura-manager.vercel.app,https://muramanager.com.br`)
