# pokeml frontend

SvelteKit (Svelte 5) single-page app for playing the pokeml bot. See "Website (step 4)" in the repo's README.

```bash
npm ci
npm run dev      # http://localhost:5173, /api goes to Django on 8001
npm run check    # type-check
npm run build    # static files in build/, served by Django
npm run types    # regenerate src/lib/api-types.ts from ../api/openapi.json
```
