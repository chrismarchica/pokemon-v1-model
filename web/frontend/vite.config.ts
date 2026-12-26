import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

// Django serves the built files (web/frontend/build) in production. In dev, Vite proxies
// /api to Django on port 8001 (Showdown already has 8000).
const API = process.env.API_URL ?? 'http://localhost:8001';

export default defineConfig({
	plugins: [
		sveltekit({
			compilerOptions: {
				// Force runes mode for the project, except for libraries. Can be removed in svelte 6.
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},
			// A single-page app: every route is rendered in the browser, from build/200.html.
			adapter: adapter({ fallback: '200.html', precompress: true })
		})
	],
	server: { proxy: { '/api': API } }
});
