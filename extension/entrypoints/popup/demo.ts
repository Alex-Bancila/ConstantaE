// Sample listing for the demo mode of `npm run dev`. App.tsx only imports this file when
// import.meta.env.DEV is true, so the sample data never ends up in a production build.
import examplePage from '../../../shared/example-page.json';
import { mockAnalysis } from '@/lib/mock';
import type { AnalysisResponse, PageData } from '@/lib/types';

export const demoPage: PageData = examplePage;

export function demoAnalysis(): AnalysisResponse {
  return mockAnalysis(demoPage);
}
