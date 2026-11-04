import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import {workbenchPlugin} from './workbenchPlugin.mjs';
export default defineConfig({plugins:[react(),workbenchPlugin()],server:{port:5173,strictPort:true,proxy:{'/api':{target:'http://127.0.0.1:8088',changeOrigin:false}}},build:{sourcemap:false}});
