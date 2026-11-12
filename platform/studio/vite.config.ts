import {defineConfig,loadEnv} from 'vite';
import react from '@vitejs/plugin-react';
import {workbenchPlugin} from './workbenchPlugin.mjs';
import {manualPlugin} from './manualPlugin.mjs';
export default defineConfig(({mode})=>({base:loadEnv(mode,'.','UAP_').UAP_STUDIO_BASE||'/',plugins:[react(),workbenchPlugin(),manualPlugin()],server:{port:5173,strictPort:true,proxy:{'/api':{target:'http://127.0.0.1:8088',changeOrigin:false}}},build:{sourcemap:false}}));
