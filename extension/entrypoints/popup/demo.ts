// Sample listing for the demo mode of `npm run dev`. App.tsx only imports this file when
// import.meta.env.DEV is true, so the sample data never ends up in a production build.
import examplePage from '../../../shared/example-page.json';
import { mockAnalysis } from '@/lib/mock';
import type { AnalysisResponse, PageData } from '@/lib/types';

// TypeScript widens the `language` field from the JSON import to `string`; the value
// is a valid Language, so assert the shape here.
export const demoPage: PageData = examplePage as PageData;

export function demoAnalysis(): AnalysisResponse {
  return mockAnalysis(demoPage);
}
