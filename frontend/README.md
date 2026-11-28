# Frontend

The React web interface of the Company Knowledge Assistant. See the [root README](../README.md) for setup, configuration and troubleshooting.

Commands, run from this folder:

```bash
npm ci                                      # install dependencies
npm run dev                                 # start on http://localhost:5173, proxying /api to the backend
npm test && npm run lint && npm run build   # tests, lint, type check and build
npm run gen:api                             # regenerate the API types after a backend contract change
```
