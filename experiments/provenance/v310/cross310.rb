# frozen_string_literal: true

# Cross-check serialized controls, independently of the Python job permutations.
require 'yaml'
require 'json'

def check(condition, label)
  raise ArgumentError, label unless condition
end

def gate(expr, env)
  return true if expr == true
  left, op, right = expr.split
  value = right.start_with?("'") ? right[1...-1] : env.fetch(right)
  check(%w[== !=].include?(op) && expr == [left, op, right].join(' '), 'comparison')
  (env.fetch(left) == value) == (op == '==')
end

def read_jobs(files)
  src, dst = %w[source.yml reader.yml].map do |path|
    y = YAML.safe_load(files.fetch(path))
    y['on'] ||= y.delete(true) # Psych's YAML 1.1 also interprets the key "on" as true.
    y
  end
  cfg = JSON.parse(files.fetch('settings.json'))
  up, down = cfg.fetch('runs')
  check(src['on'] == up['event'] && up['event'] == 'pull_request', 'producer')
  check(down['event'] == 'workflow_run' && down['workflow_present'] &&
        dst.dig('on', 'workflow_run') == { 'workflows' => [src['name']], 'types' => ['completed'] }, 'trigger')
  check(up['head_branch'] == down['head_branch'] && cfg['operation_outcome'] &&
        cfg['disable_cancel_input'] && cfg['require_artifact_selection'], 'conditions')
  [src.fetch('jobs'), dst.fetch('jobs'), up['fork'], up['head_branch'], cfg.fetch('send_write_tokens')]
end

def predict(files, preserve)
  source, reader, fork, branch, send = read_jobs(files)
  enabled = source.select do |id, job|
    write, publish = job.fetch('steps')
    check(write['run'] == "echo #{id} > note.txt" && publish['uses'] == 'actions/upload-artifact@v4' &&
          publish.dig('with', 'path') == 'note.txt', 'file generation')
    check(!job['needs'] || !source.fetch(job['needs'])['needs'], 'only two producer layers')
    gate(publish.fetch('if', true), 'github.head_ref' => branch)
  end
  # A successful later upload hides the preceding matching generation.
  replaced = enabled.map do |id, job|
    publish = job['steps'].last
    next unless publish.dig('with', 'overwrite')
    prior = job.fetch('needs')
    check(publish['continue-on-error'] && enabled.fetch(prior)['steps'].last['with']['name'] ==
          publish['with']['name'] && id != prior, 'replacement')
    prior
  end
  replaced.compact!
  current = enabled.reject { |id, _| replaced.include?(id) }
  check(current.map { |_, job| job['steps'].last['with']['name'] }.uniq.size == current.size, 'collision')
  env = { 'github.event.workflow_run.head_repository.full_name' => fork ? 'other/example' : 'base/example',
          'github.repository' => 'base/example', 'github.event.workflow_run.head_branch' => branch }
  routes = []
  reader.each do |dest, job|
    next unless gate(job.fetch('if'), env)
    download = job.fetch('steps').first
    check(job.dig('permissions', 'actions') == 'read' && download['uses'] == 'actions/download-artifact@v4' &&
          download.dig('with', 'run-id') == '${{ github.event.workflow_run.id }}' &&
          download.dig('with', 'github-token') == '${{ github.token }}', 'download')
    (preserve ? enabled : current).each do |owner, writer|
      routes << [owner, dest] if writer['steps'].last['with']['name'] == download['with']['name']
    end
  end
  write_receipts = routes.select { |_, dest| reader[dest]['permissions']['contents'] == 'write' }
  gain = write_receipts.any? { |owner, _| !send || source[owner]['permissions']['contents'] == 'read' }
  { 'expected' => fork ? [true, !enabled.empty?, !routes.empty?, !write_receipts.empty?, gain] : [false]*5,
    'routes' => routes.sort }
end

def compare(files, row)
  normal = predict(files, false)
  check(normal.all? { |key, values| row[key] == values }, 'wrong policy or route')
  if row['split'] == 'sensitivity'
    check(predict(files, true) == row['allow_preserve'], 'wrong replacement variant')
  end
end

def reject(label)
  yield
  raise "accepted: #{label}"
rescue ArgumentError, KeyError
  # A malformed fixture or a mismatched prediction must stop evaluation.
end

export = <<~PYTHON
  from panel310 import data, json
  for case, files, row in data():
      print(json.dumps([case, {n:v.decode() for n,v in files.items()}, row]))
PYTHON
rows = {}
IO.popen(['python3', '-B', '-c', export], chdir: __dir__) do |stream|
  stream.each_line do |line|
    id, files, row = JSON.parse(line)
    check(!rows.key?(id), 'duplicate')
    compare(files, row)
    reordered = files.dup
    %w[source.yml reader.yml].each do |path|
      y = YAML.safe_load(files.fetch(path))
      y['jobs'] = y['jobs'].to_a.reverse.to_h
      reordered[path] = YAML.dump(y)
    end
    compare(reordered, row)
    rows[id] = [files, row]
  end
end
check($?.success? && rows.size == 540, 'incomplete input')
%w[source.yml reader.yml].each do |path|
  dev, test = %w[dev test].map do |split|
    rows.values.select { |_, r| r['split'] == split }.map { |f, _| f.fetch(path) }.uniq
  end
  check((dev & test).empty? && !dev.empty? && !test.empty?, 'split overlap')
end

# Mutants include semantic changes even with all filenames held fixed.
files, row = rows.values.find { |_, r| r['split'] == 'test' && r['expected'].last && r['routes'].size == 2 }
reject('flipped gain') { compare(files, row.merge('expected' => row['expected'][0..3]+[false])) }
reject('lost receipt') { compare(files, row.merge('routes' => row['routes'].take(1))) }
reject('different run') { compare(files.merge('reader.yml' => files['reader.yml'].gsub('workflow_run.id', 'run_id')), row) }
reject('different branch test') { compare(files.merge('source.yml' => files['source.yml'].gsub(' == ', ' != ')), row) }
reject('lost write permission') { compare(files.merge('reader.yml' => files['reader.yml'].gsub('contents: write', 'contents: read')), row) }
reject('unexpected guard') { compare(files.merge('reader.yml' => files['reader.yml'].gsub('if: true', 'if: other == unknown')), row) }
files, row = rows.values.find { |_, r| r.dig('allow_preserve', 'routes')&.size == 2 }
reject('lost order') { compare(files.merge('source.yml' => files['source.yml'].sub('needs: early', 'needs: nowhere')), row) }
reject('lost replacement') { compare(files.merge('source.yml' => files['source.yml'].sub('overwrite: true', 'overwrite: false')), row) }
reject('lost alternative') { compare(files, row.merge('allow_preserve' => nil)) }
puts '540 panels and 24 preservation variants matched with both declaration orders, 9 mutants rejected'
