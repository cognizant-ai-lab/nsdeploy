import assert from 'node:assert/strict';
import test from 'node:test';

import { providerForApiKey } from '../nsdeploy/runtime/ui.js';

// The settings panel with a Google AI Studio key (#59): the default model against Google's
// "models/..." list, and "AQ." keys. The engine's side, Gemini's thought signatures and
// parallel tool calls, is in gemini_native.test.mjs.
const MODEL = 'gemini-3.8-flash';

test('the Google default model is accepted against a models/... list', async () => {
  // The settings panel (ui.js validateConfiguredModel) checks the model with model.js
  // isPublishedModel, so the test calls it directly.
  const { isPublishedModel } = await import('../nsdeploy/runtime/model.js');
  assert.equal(typeof isPublishedModel, 'function', 'model.js has no isPublishedModel check');
  const googleModels = ['models/gemini-3.8-flash', 'models/gemini-2.5-flash'];
  assert.equal(providerForApiKey('AIza-example').model, MODEL);
  assert.equal(isPublishedModel(MODEL, googleModels), true);
  assert.equal(isPublishedModel('models/gemini-3.8-flash', googleModels), true);
  assert.equal(isPublishedModel('gemini-9-unknown', googleModels), false);
});

test('a model typed with models/ is still rejected by a provider whose list has no prefix', async () => {
  const { isPublishedModel } = await import('../nsdeploy/runtime/model.js');
  const openaiModels = ['gpt-5.5', 'gpt-5.4-mini'];
  assert.equal(isPublishedModel('gpt-5.5', openaiModels), true);
  assert.equal(isPublishedModel('models/gpt-5.5', openaiModels), false);
});

test('an AQ. key is recognised as a Google AI Studio key', () => {
  // New AI Studio keys start with "AQ."; keys made earlier start with "AIza".
  assert.equal(providerForApiKey('AQ.example')?.name, 'Google AI Studio');
});
